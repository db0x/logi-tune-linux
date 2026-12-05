# SPDX-License-Identifier: GPL-3.0-or-later
"""O daemon: aplica perfis conforme a janela em foco e trata botões desviados.

Um único laço cuida das duas fontes de evento. Tanto o X quanto o hidraw
expõem um descritor de arquivo, então ficamos bloqueados em ``select`` até que
um dos dois tenha algo — sem timers, sem polling, sem consumo em repouso.
"""

from __future__ import annotations

import logging
import select
import signal
import sys
import time
from dataclasses import dataclass

from logitune import config as config_module
from logitune.actions import ActionError, ResolvedAction, UnknownAction, resolve
from logitune.actions.backends import keys as keys_backend
from logitune.actions.binding import WHEEL_OFF
from logitune.actions.gestures import Feedback, Gesture, GestureRecognizer
from logitune.actions.power import BatteryGate
from logitune.actions.switcher import AppSwitcher, DetentCounter
from logitune.hidpp.features.haptic import Waveform
from logitune.hidpp.notifications import ThumbWheelStatus
from logitune.config import Config, Settings
from logitune.daemon.focus import FocusWatcher, Window
from logitune.daemon.summary import describe_changes
from logitune.device import LogitechDevice, close_devices, discover_devices
from logitune.hidpp.device import HidppError, NoResponse
from logitune.hidpp.features.scroll import WheelMode
from logitune.hidpp.notifications import NotificationListener

logger = logging.getLogger(__name__)

#: Teto de relatórios processados por acordada do ``select``. Existe para que
#: um dispositivo com muito tráfego não impeça o laço de olhar o foco.
_MAX_REPORTS_PER_CYCLE = 256

#: Espera entre o receptor dizer que o mouse voltou e reaplicar o perfil. Logo
#: ao reconectar o mouse ainda recusa comandos; um segundo bastou em todas as
#: medições, e ninguém nota o atraso.
_REAPPLY_DELAY = 1.0

#: Intervalo mínimo entre dois toques do motor na roda do polegar. Um giro
#: rápido fecha 30 a 40 detents por segundo, mais do que o enlace aguenta (uns
#: 22 ms por comando pelo receptor Bolt). Acima disso o toque vira uma textura
#: regular em vez de uma fila que chega atrasada.
_WHEEL_TICK_INTERVAL = 0.045

#: De quanto em quanto tempo ler a bateria para o tooltip do painel. A carga
#: muda devagar, e cada leitura é uma ida e volta pelo rádio.
_BATTERY_POLL = 300.0

#: Sem mouse, de quanto em quanto tempo procurar de novo. Achar um mouse
#: custa uma varredura do /dev/hidraw e um ping, barato o bastante.
_DEVICE_POLL = 3.0

#: Um mouse que acabou de aparecer ainda se arruma por um instante: responde,
#: aceita o perfil, e depois esquece os botões desviados sem avisar. Por isso
#: o perfil vai de novo um pouco depois.
_SETTLE_DELAY = 2.0


def apply_settings(device: LogitechDevice, settings: Settings) -> list[str]:
    """Aplica o que o perfil pede. Devolve a lista do que mudou de fato."""
    changes: list[str] = []

    def attempt(description: str, action) -> None:
        try:
            action()
        except (HidppError, NoResponse, OSError) as exc:
            logger.warning("não consegui %s: %s", description, exc)
        else:
            changes.append(description)

    if settings.dpi is not None and device.dpi:
        if device.dpi.get_dpi().current != settings.dpi:
            attempt(f"DPI {settings.dpi}", lambda: device.dpi.set_dpi(settings.dpi))

    if device.smartshift:
        state = device.smartshift.get_state()
        if settings.smartshift is not None and state.auto_disengage != settings.smartshift:
            attempt(
                f"SmartShift {settings.smartshift}",
                lambda: device.smartshift.set_state(auto_disengage=settings.smartshift),
            )
        if settings.ratchet is not None:
            desired = WheelMode.RATCHET if settings.ratchet else WheelMode.FREESPIN
            if state.mode is not desired:
                attempt(
                    f"roda {desired.label}",
                    lambda: device.smartshift.set_state(mode=desired),
                )

    if device.wheel:
        state = device.wheel.get_state()
        if settings.invert_scroll is not None and state.inverted != settings.invert_scroll:
            attempt(
                f"roda {'invertida' if settings.invert_scroll else 'normal'}",
                lambda: device.wheel.set_state(inverted=settings.invert_scroll),
            )
        if settings.hires_scroll is not None and state.high_resolution != settings.hires_scroll:
            attempt(
                f"alta resolução {'on' if settings.hires_scroll else 'off'}",
                lambda: device.wheel.set_state(high_resolution=settings.hires_scroll),
            )

    if device.thumbwheel and settings.invert_thumb is not None:
        if device.thumbwheel.get_state().inverted != settings.invert_thumb:
            attempt(
                f"polegar {'invertido' if settings.invert_thumb else 'normal'}",
                lambda: device.thumbwheel.set_state(inverted=settings.invert_thumb),
            )

    if device.controls:
        for source, target in settings.button_pairs():
            current = device.controls.get_reporting(source)
            if current.remapped_to != target:
                attempt(
                    f"botão 0x{source:04X}→0x{target:04X}",
                    lambda s=source, t=target: device.controls.set_reporting(s, remap_to=t),
                )

    return changes


@dataclass
class DaemonState:
    profile_name: str = ""
    window: Window | None = None


class Daemon:
    """Laço principal do serviço."""

    def __init__(
        self, config: Config, device: LogitechDevice, *, just_appeared: bool = False
    ) -> None:
        self.config = config
        self.device = device
        #: O mouse acabou de surgir (o daemon estava esperando por ele).
        self._just_appeared = just_appeared
        self.focus = FocusWatcher()
        self.listener = NotificationListener(device.hidpp)
        self.state = DaemonState()
        self._running = True
        #: Marcado pelo SIGHUP; o laço recarrega na volta do select.
        self._reload_requested = False
        #: Botões que desviamos e precisamos restaurar ao sair.
        self._diverted: list[int] = []
        #: Botões que disparam no clique, sem gesto: CID para ação.
        self._actions: dict[int, ResolvedAction] = {}
        #: Ações que duram (segurar uma tecla), pelo botão que as segura.
        self._held: dict[int, ResolvedAction] = {}
        #: Botões com gestos: CID para gesto para ação.
        self._gestures: dict[int, dict[Gesture, ResolvedAction]] = {}
        #: O que a roda do polegar faz no perfil ativo.
        self._wheel = None
        self._wheel_diverted = False
        #: Se a roda dá um toque háptico por detent no perfil ativo.
        self._wheel_haptics = False
        self._last_wheel_tick = 0.0
        #: Quando reaplicar o perfil depois de o mouse reconectar.
        self._reapply_at: float | None = None
        #: Quando ler a bateria de novo; ``None`` com o mouse desconectado.
        self._battery_at: float | None = 0.0
        self._switcher = AppSwitcher(idle_ms=config.switcher_idle_ms)
        #: Junta as unidades de giro em detents; a proporção sai do
        #: próprio dispositivo em _setup_wheel.
        self._detents = DetentCounter()
        self._power = BatteryGate(config.haptics_below)
        self._recognizer = GestureRecognizer(
            config.gesture_thresholds(),
            bound=lambda cid: self._gestures.get(cid, {}).keys(),
            feedback=self._haptic_feedback,
        )

    # -- ciclo de vida -------------------------------------------------

    def stop(self, *_args) -> None:
        self._running = False

    def request_reload(self, *_args) -> None:
        """Anota que a configuração mudou. Chamado de dentro do SIGHUP.

        Um handler de sinal roda em cima de qualquer ponto do programa, então
        aqui só se marca uma flag: reler o arquivo e falar com o dispositivo
        acontece no laço, onde o estado é consistente.
        """
        self._reload_requested = True

    def _reload_config(self) -> None:
        """Relê a configuração e reaplica o perfil ativo."""
        self._reload_requested = False
        try:
            self.config = config_module.load()
        except Exception as exc:  # noqa: BLE001 - config ruim não derruba o daemon
            logger.error("não consegui recarregar a configuração: %s", exc)
            return

        logger.info("configuração recarregada")
        self._recognizer.thresholds = self.config.gesture_thresholds()
        self._switcher.idle_ms = self.config.switcher_idle_ms
        self._power.threshold = self.config.haptics_below
        self._power.invalidate()
        # Forçar a reavaliação: sem isto o perfil de mesmo nome seria
        # considerado já aplicado e nada mudaria.
        self.state.profile_name = ""
        self._apply_for_window(self.focus.current())

    def _resolve_bindings(
        self, settings: Settings
    ) -> tuple[dict[int, ResolvedAction], dict[int, dict[Gesture, ResolvedAction]]]:
        """Traduz a configuração em ações prontas para rodar.

        O que não resolve fica de fora, e o botão mantém a função de fábrica.
        Essa é a escolha deliberada: um botão desviado cuja ação falha não faz
        nada e não avisa, o que é pior do que um botão que continua clicando.
        """
        cliques: dict[int, ResolvedAction] = {}
        gestos: dict[int, dict[Gesture, ResolvedAction]] = {}

        def preparar(cid: int, binding, gesto: Gesture | None) -> ResolvedAction | None:
            onde = f"botão 0x{cid:04X}" + (f" ({gesto.label})" if gesto else "")
            try:
                acao = resolve(binding)
            except UnknownAction as exc:
                logger.warning("%s: %s", onde, exc)
                return None

            disponivel = acao.available()
            if not disponivel.usable:
                logger.warning(
                    "%s segue de fábrica: %s não roda aqui (%s)",
                    onde, acao.label, disponivel.reason,
                )
                return None
            if not disponivel.ok:
                logger.info("%s → %s (%s)", onde, acao.label, disponivel.reason)
            return acao

        gestos_ligados = self.config.gestures_enabled

        for cid, binding in settings.binding_pairs():
            if binding.gestures:
                if not gestos_ligados:
                    # Desligado quer dizer desligado: o botão volta à função
                    # de fábrica em vez de disparar um gesto pela metade.
                    logger.info(
                        "botão 0x%04X tem gestos, mas eles estão desligados", cid
                    )
                    continue
                # Um botão com gestos precisa do reconhecedor, então o clique
                # direto não se aplica nem quando há um "press" configurado.
                preparadas = {
                    gesto: acao
                    for gesto, acao in (
                        (g, preparar(cid, b, g)) for g, b in binding.gestures.items()
                    )
                    if acao is not None
                }
                if preparadas:
                    gestos[cid] = preparadas
                continue

            if binding.press is None:
                continue
            acao = preparar(cid, binding.press, None)
            if acao is not None:
                cliques[cid] = acao

        return cliques, gestos

    def _setup_actions(self, settings: Settings) -> None:
        """Desvia os botões que têm ação e libera os que não têm mais."""
        # Trocar de perfil com o botão ainda em baixo deixaria a tecla presa:
        # o "soltou" chegaria para o vínculo novo, não para o que a segurou.
        self._release_held()
        if self.device.controls is None:
            return

        cliques, gestos = self._resolve_bindings(settings)
        desired = {**cliques, **gestos}
        controls = {c.control_id: c for c in self.device.controls.list_controls()}

        for cid in list(self._diverted):
            if cid not in desired:
                try:
                    # O raw_xy cai junto: deixá-lo ligado faria o mouse
                    # continuar mandando movimento para ninguém.
                    self.device.controls.set_reporting(cid, diverted=False, raw_xy=False)
                except (HidppError, NoResponse):
                    logger.warning("não consegui liberar o botão 0x%04X", cid)
                else:
                    self._diverted.remove(cid)

        for cid in desired:
            control = controls.get(cid)
            if control is None:
                logger.warning("o dispositivo não tem o controle 0x%04X", cid)
                continue
            if not control.is_divertable:
                logger.warning("o controle %s não pode ser desviado", control.label)
                continue
            if cid in self._diverted:
                continue
            # Só os botões com gestos pedem movimento: ligar raw_xy num botão
            # de clique seria tráfego e latência sem uso.
            quer_movimento = cid in gestos
            try:
                self.device.controls.set_reporting(
                    cid, diverted=True, raw_xy=quer_movimento
                )
            except (HidppError, NoResponse) as exc:
                logger.warning("não consegui desviar %s: %s", control.label, exc)
            else:
                self._diverted.append(cid)

        self._actions = cliques
        self._gestures = gestos
        # Uma troca de perfil invalida qualquer pressionada em andamento.
        self._recognizer.reset()
        self._setup_wheel(settings)

    def _setup_wheel(self, settings: Settings) -> None:
        """Desvia a roda do polegar quando ela tem ação, e devolve quando não.

        Desviada, a roda para de gerar rolagem horizontal e passa a reportar
        por HID++. Só vale desviá-la se houver quem leia — senão a pessoa
        perde a rolagem e não ganha nada.
        """
        self._wheel_haptics = bool(settings.wheel_haptics)
        if self.device.thumbwheel is None:
            return

        desejado = settings.wheel_binding()
        if not desejado.diverts:
            self._wheel = None
            self._switcher.cancel()
            if self._wheel_diverted:
                self._divert_wheel(False)
            return

        self._wheel = desejado
        if not self._wheel_diverted:
            self._divert_wheel(True)
            self._detents = DetentCounter(self._units_per_detent())

    def _units_per_detent(self) -> int:
        """Quantas unidades desviadas cabem num clique da roda.

        Vem do dispositivo, não de constante: é a razão entre a resolução
        desviada e a nativa, e ela muda de modelo para modelo.
        """
        try:
            info = self.device.thumbwheel.get_info()
        except (HidppError, NoResponse) as exc:
            logger.warning("não consegui ler a resolução da roda: %s", exc)
            return 1
        if not info.native_resolution:
            return 1
        return max(1, round(info.diverted_resolution / info.native_resolution))

    def _divert_wheel(self, diverted: bool) -> None:
        try:
            self.device.thumbwheel.set_state(diverted=diverted)
        except (HidppError, NoResponse) as exc:
            logger.warning("não consegui mexer no desvio da roda do polegar: %s", exc)
            return
        self._wheel_diverted = diverted
        logger.info(
            "roda do polegar %s", "desviada" if diverted else "de volta à rolagem"
        )

    def _handle_wheel(self, event) -> None:
        """Um evento de giro da roda do polegar."""
        if self._wheel is None:
            return
        if event.status is ThumbWheelStatus.STOP:
            # O giro acabou: o que sobrou não vira detent no próximo.
            self._detents.reset()
            return

        detents = self._detents.feed(event.delta)
        if detents == 0:
            return

        if self._wheel.stateful == WHEEL_OFF:
            # Desligada: desviada só para não rolar, e o giro morre aqui.
            return

        self._wheel_tick()

        if self._wheel.stateful == "window.switch_apps":
            for _ in range(min(abs(detents), 16)):
                self._switcher.step(1 if detents > 0 else -1)
            return

        binding = self._wheel.for_direction(detents)
        if binding is None:
            return
        try:
            acao = resolve(binding)
        except UnknownAction as exc:
            logger.warning("roda do polegar: %s", exc)
            return
        # Um giro rápido fecha vários detents de uma vez, e repetir a ação por
        # detent é o que faz o volume acompanhar a mão.
        for _ in range(min(abs(detents), 8)):
            self._run(acao)

    def _publish_battery(self) -> None:
        """Lê a carga e a manda para o tooltip do painel."""
        self._battery_at = time.monotonic() + _BATTERY_POLL
        if self.device.battery is None:
            self._battery_at = None
            return
        try:
            estado = self.device.battery.get_status()
        except (HidppError, NoResponse) as exc:
            logger.debug("não consegui ler a bateria: %s", exc)
            return
        self.focus.publish_battery(estado.percentage, estado.is_charging)

    def _wheel_tick(self) -> None:
        """Um toque curto do motor por detent, quando o perfil pede.

        A roda do polegar gira lisa, sem cliques; o toque é o que dá a ela a
        sensação de detents. Vai sem esperar resposta e com intervalo mínimo,
        para nunca atrasar a ação do giro.
        """
        if not self._wheel_haptics or self.device.haptic is None:
            return
        agora = time.monotonic()
        if agora - self._last_wheel_tick < _WHEEL_TICK_INTERVAL:
            return
        if not self._power.allows_haptics(self.device):
            return
        self._last_wheel_tick = agora
        try:
            self.device.haptic.play_nowait(int(Waveform.TICK))
        except (HidppError, NoResponse, OSError, ValueError) as exc:
            logger.debug("não consegui tocar na roda: %s", exc)

    # -- reconexão -----------------------------------------------------

    def _on_connection(self, conexao) -> None:
        """O receptor avisou que o mouse caiu ou voltou.

        Ao voltar — ligado de novo, acordado de uma noite de sono, de volta de
        outro computador — o mouse esqueceu DPI, roda do polegar e botões
        desviados. O perfil é reaplicado um instante depois, quando ele já
        aceita comandos.
        """
        if not conexao.linked:
            logger.info("o mouse desconectou")
            self._reapply_at = None
            # Um mouse desligado não responde; ler a bateria só gastaria tempo.
            self._battery_at = None
            # O painel diz "nenhum mouse" em vez de seguir mostrando um perfil
            # que nada está aplicando.
            self.focus.publish_device("")
            # Nenhum "soltou" vai chegar de um mouse desligado: nem para uma
            # tecla segura por um botão, nem para o Alt do alternador.
            self._release_held()
            self._switcher.cancel()
            self._recognizer.reset()
            return
        logger.info("o mouse reconectou; reaplicando o perfil")
        self._reapply_at = time.monotonic() + _REAPPLY_DELAY

    def _reapply(self) -> None:
        """Aplica o perfil de novo, como se fosse a primeira vez."""
        # O mouse esqueceu os desvios: a nossa lista diria que já estão feitos
        # e nada seria refeito. O mesmo para o nome do perfil, que faria o
        # _apply_for_window achar que não há nada a mudar.
        self._diverted.clear()
        self._wheel_diverted = False
        self.state.profile_name = ""
        self.focus.publish_device(self.device.name)
        self._apply_for_window(self.focus.current())
        # A carga pode ter mudado enquanto ele estava fora (carregando, talvez).
        self._battery_at = 0.0

    def _release_held(self) -> None:
        """Solta tudo o que algum botão estava segurando."""
        # _release tira o botão de _held, então não dá para iterar sobre ele.
        while self._held:
            self._release(next(iter(self._held)))

    def _release(self, cid: int) -> None:
        action = self._held.pop(cid, None)
        if action is None:
            return
        try:
            action.release(self.device, power=self._power)
        except ActionError as exc:
            logger.error("não consegui soltar %s: %s", action.spec.id, exc)
        except Exception:  # noqa: BLE001 - como em _run
            logger.exception("erro inesperado ao soltar %s", action.spec.id)

    def restore(self) -> None:
        """Devolve os botões desviados ao comportamento normal.

        Sem isso, um botão desviado continuaria mudo depois que o daemon saísse.
        """
        self._release_held()
        if self.device.controls is None:
            return
        for cid in self._diverted:
            try:
                self.device.controls.set_reporting(cid, diverted=False, raw_xy=False)
            except (HidppError, NoResponse) as exc:
                logger.error("o botão 0x%04X ficou desviado: %s", cid, exc)
        self._diverted.clear()

        # A roda e o teclado virtual também precisam voltar: uma roda desviada
        # deixa de rolar, e uma tecla segurada sobrevive a quem a segurou.
        self._switcher.cancel()
        if self._wheel_diverted:
            self._divert_wheel(False)

    # -- reações -------------------------------------------------------

    def _apply_for_window(self, window: Window | None) -> None:
        window_class = window.wm_class if window else ""
        window_title = window.title if window else ""
        name, settings = self.config.settings_for(window_class, window_title)

        if name == self.state.profile_name:
            return

        logger.info("perfil %r para %s", name, window or "(sem janela)")
        if window is not None:
            # O título só aparece em depuração, ligada de propósito por quem
            # está investigando algo.
            logger.debug("janela em foco: %s", window.detailed)
        changes = apply_settings(self.device, settings)
        if changes:
            logger.info("  aplicado: %s", ", ".join(changes))
        self._setup_actions(settings)
        self.state.profile_name = name
        self.state.window = window
        # O painel do GNOME só mostra perfis de aplicação; o padrão não é
        # novidade. Pergunta ao config em vez de comparar com o nome, que um
        # perfil poderia repetir.
        perfil = self.config.profile_for(window_class, window_title)
        # As mudanças vão antes do nome, para o tooltip nunca juntar o perfil
        # novo com a lista do anterior.
        self.focus.publish_changes(
            describe_changes(self.config.default, perfil.settings) if perfil else []
        )
        self.focus.publish_profile(name if perfil is not None else "")

    def _haptic_feedback(self, kind: Feedback, gesture: Gesture) -> None:
        """Vibra para confirmar um gesto.

        É o que torna o gesto usável sem olhar para a tela: um toque curto
        quando a direção é reconhecida, e outro quando a ação dispara.
        """
        if self.device.haptic is None:
            return
        if not self._power.allows_haptics(self.device):
            return
        waveform = Waveform.TICK if kind is Feedback.CROSSED else Waveform.CLICK
        try:
            self.device.haptic.play(int(waveform))
        except (HidppError, NoResponse, OSError, ValueError) as exc:
            logger.debug("não consegui vibrar: %s", exc)

    def _dispatch_gestures(self, reconhecidos) -> None:
        for reconhecido in reconhecidos:
            acao = self._gestures.get(reconhecido.cid, {}).get(reconhecido.gesture)
            if acao is None:
                logger.debug(
                    "0x%04X: %s sem ação", reconhecido.cid, reconhecido.gesture.label
                )
                continue
            logger.info(
                "botão 0x%04X %s → %s",
                reconhecido.cid, reconhecido.gesture.label, acao.label,
            )
            self._run(acao)

    def _fire(self, cid: int, action: ResolvedAction) -> None:
        """Executa a ação de um botão de clique."""
        logger.info("botão 0x%04X → %s", cid, action.label)
        self._run(action, held_by=cid)

    def _run(self, action: ResolvedAction, held_by: int | None = None) -> None:
        """Executa uma ação sem deixar que ela derrube o daemon.

        Uma ação que dura fica segura pelo botão ``held_by`` até ele ser solto.
        Sem botão para esperar — um gesto, um giro da roda — ela é solta na
        hora, e segurar vira um toque.
        """
        try:
            action.run(self.device, power=self._power)
        except ActionError as exc:
            logger.error("a ação %s falhou: %s", action.spec.id, exc)
            return
        except Exception:  # noqa: BLE001 - um backend novo não pode matar o laço
            logger.exception("erro inesperado na ação %s", action.spec.id)
            return
        if not action.holds:
            return
        chave = held_by if held_by is not None else -1
        self._release(chave)  # um botão não segura duas vezes
        self._held[chave] = action
        if held_by is None:
            self._release(chave)

    def _handle_device_event(self) -> None:
        """Processa tudo que o dispositivo enfileirou desde a última acordada.

        Um relatório por ciclo não basta. A fila do hidraw é limitada e, ao
        transbordar, o kernel descarta o relatório mais antigo — que pode ser
        justamente o que avisa que o botão foi solto, deixando o estado preso
        em "pressionado". O limite por ciclo evita que um dispositivo tagarela
        monopolize o laço e atrase a leitura do foco de janela.
        """
        for _ in range(_MAX_REPORTS_PER_CYCLE):
            notification = self.listener.poll(timeout=0)
            if notification is None:
                return

            conexao = self.listener.as_connection_event(notification)
            if conexao is not None:
                self._on_connection(conexao)
                continue

            giro = self.listener.as_thumbwheel_event(notification)
            if giro is not None:
                self._handle_wheel(giro)
                continue

            movement = self.listener.as_raw_movement(notification)
            if movement is not None:
                self._dispatch_gestures(
                    self._recognizer.movement(movement.dx, movement.dy)
                )
                continue

            event = self.listener.as_button_event(notification)
            if event is None:
                logger.debug("notificação: %s", notification)
                continue

            for cid in event.just_pressed:
                if cid in self._gestures:
                    self._recognizer.press(cid)
                    continue
                action = self._actions.get(cid)
                if action is not None:
                    self._fire(cid, action)

            for cid in event.just_released:
                if cid in self._gestures:
                    self._dispatch_gestures(self._recognizer.release(cid))
                self._release(cid)

        logger.debug("limite de relatórios por ciclo atingido")

    # -- laço ----------------------------------------------------------

    def run(self) -> int:
        has_focus = self.focus.open()
        self.focus.publish_device(self.device.name)
        if has_focus:
            self._apply_for_window(self.focus.current())
        else:
            # Sem observação de foco ainda faz sentido aplicar o padrão.
            self._apply_for_window(None)

        if self._just_appeared:
            # O aviso de conexão do receptor, que faria o reaplicar sozinho,
            # chegou antes de o daemon abrir o mouse e se perdeu. Sem isto, os
            # botões ficavam mudos depois de acordar o notebook na dock: o
            # mouse esquecia os desvios, e a nossa lista dizia que já estavam
            # feitos.
            self._reapply_at = time.monotonic() + _SETTLE_DELAY

        signal.signal(signal.SIGINT, self.stop)
        signal.signal(signal.SIGTERM, self.stop)
        # SIGHUP recarrega: é como a interface avisa que a configuração mudou,
        # sem precisar derrubar o serviço e perder o estado dos botões.
        signal.signal(signal.SIGHUP, self.request_reload)
        # As ações que abrem programas são disparadas e esquecidas: nunca
        # esperamos por elas. O módulo subprocess recolhe os filhos anteriores
        # só quando um novo Popen é criado, então sem isto o último comando
        # executado fica como defunct até que outro botão seja acionado. Passar
        # SIGCHLD para SIG_IGN entrega a colheita ao kernel, que a faz na hora.
        signal.signal(signal.SIGCHLD, signal.SIG_IGN)

        device_fd = self.device.transport.fileno
        focus_fd = self.focus.fileno

        logger.info(
            "daemon ativo em %s%s",
            self.device.name,
            "" if has_focus else " (sem perfis por aplicação)",
        )

        try:
            while self._running:
                watched = [device_fd] + ([focus_fd] if focus_fd is not None else [])
                # Um gesto que depende do tempo — o hold, a janela do duplo
                # toque — nunca chegaria na hora se o laço dormisse o segundo
                # inteiro esperando um descritor falar.
                prazos = [
                    p
                    for p in (
                        self._recognizer.next_deadline(),
                        self._switcher.next_deadline(),
                        None
                        if self._reapply_at is None
                        else max(0.0, self._reapply_at - time.monotonic()),
                        None
                        if self._battery_at is None
                        else max(0.0, self._battery_at - time.monotonic()),
                    )
                    if p is not None
                ]
                espera = min([1.0, *prazos])
                try:
                    ready, _, _ = select.select(watched, [], [], espera)
                except InterruptedError:
                    continue
                except OSError as exc:
                    logger.error("o dispositivo desapareceu: %s", exc)
                    return 1

                if self._reload_requested:
                    self._reload_config()

                self._dispatch_gestures(self._recognizer.tick())
                # Confirma a escolha do alternador quando a roda para.
                self._switcher.tick()

                # Um mouse que caiu no meio de uma conversa responde com erro.
                # Isso é passageiro e não pode derrubar o daemon — antes
                # derrubava, e só o reinício pelo systemd salvava o perfil.
                try:
                    if self._reapply_at is not None and time.monotonic() >= self._reapply_at:
                        self._reapply_at = None
                        self._reapply()

                    if self._battery_at is not None and time.monotonic() >= self._battery_at:
                        self._publish_battery()

                    if focus_fd is not None and focus_fd in ready:
                        if self.focus.drain_events():
                            self._apply_for_window(self.focus.current())

                    if device_fd in ready:
                        self._handle_device_event()
                except (HidppError, NoResponse) as exc:
                    logger.warning("o mouse não respondeu: %s", exc)
                except OSError as exc:
                    # O nó hidraw sumiu: receptor desplugado, Bluetooth caiu.
                    # Não é passageiro como um erro HID++. Antes isto derrubava
                    # o daemon, o painel dizia "serviço parado" até o systemd
                    # reiniciar; agora main() volta a esperar o mouse e o
                    # painel diz logo que ele falta.
                    logger.error("o dispositivo desapareceu: %s", exc)
                    return 1
        finally:
            try:
                self.restore()
            except OSError as exc:
                # O receptor já se foi: não há o que restaurar nele, e o resto
                # da limpeza (a conexão com o painel, as teclas seguras)
                # precisa acontecer mesmo assim.
                logger.debug("nada a restaurar, o dispositivo sumiu: %s", exc)
            self.focus.close()
            keys_backend.close()

        logger.info("daemon encerrado")
        return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="logitune-daemon",
        description="Aplica perfis do logi-tune-linux conforme a janela em foco.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="mostra o tráfego HID++")
    parser.add_argument(
        "--write-example",
        action="store_true",
        help="escreve uma configuração de exemplo e sai",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.write_example:
        path = config_module.example_config().save()
        print(f"Configuração de exemplo escrita em {path}")
        return 0

    aviso = config_module.check_permissions()
    if aviso:
        logger.warning("%s", aviso)

    config = config_module.load()

    # Sem mouse o serviço espera em vez de sair. Saindo, o systemd o
    # reiniciava a cada cinco segundos, o journal enchia, e o painel do GNOME
    # dizia "serviço parado" quando o que faltava era o mouse.
    # Só o mouse que já estava lá quando o serviço subiu está assentado; um
    # que apareceu durante a espera, ou voltou depois de sumir, acabou de
    # conectar.
    just_appeared = False
    while True:
        devices = _discover()
        if not devices:
            devices = wait_for_device()
            if devices is None:
                return 0
            just_appeared = True
        daemon = Daemon(config, devices[0], just_appeared=just_appeared)
        try:
            codigo = daemon.run()
        finally:
            close_devices(devices)
        if not daemon._running:
            # Parado por sinal: é para sair mesmo.
            return codigo
        # O receptor sumiu (desplugado, hub do monitor dormiu): volta a esperar.
        logger.info("o mouse sumiu; esperando ele voltar")
        config = config_module.load()
        just_appeared = True


def wait_for_device(poll: float = _DEVICE_POLL) -> list[LogitechDevice] | None:
    """Espera um mouse Logitech aparecer. ``None`` se pedirem para parar.

    Enquanto espera, diz ao painel do GNOME que não há mouse, para ele mostrar
    isso em vez de "serviço parado".
    """
    import threading

    devices = _discover()
    if devices:
        return devices

    parar = threading.Event()
    signal.signal(signal.SIGINT, lambda *_a: parar.set())
    signal.signal(signal.SIGTERM, lambda *_a: parar.set())

    painel = FocusWatcher()
    painel.open()
    painel.publish_device("")
    painel.publish_changes([])
    painel.publish_profile("")
    logger.warning("nenhum mouse Logitech encontrado; esperando um aparecer")
    try:
        while not parar.wait(poll):
            devices = _discover()
            if devices:
                logger.info("mouse encontrado: %s", devices[0].name)
                return devices
        return None
    finally:
        painel.close()


def _discover() -> list[LogitechDevice]:
    try:
        return discover_devices()
    except (OSError, HidppError, NoResponse) as exc:
        logger.debug("procura por mouse falhou: %s", exc)
        return []


if __name__ == "__main__":
    sys.exit(main())
