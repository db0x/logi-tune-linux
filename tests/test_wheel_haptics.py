# SPDX-License-Identifier: GPL-3.0-or-later
"""Um toque do motor háptico por detent da roda do polegar.

A roda gira lisa; o toque dá a ela a sensação de cliques. Os riscos são dois:
atrasar a ação do giro (cada comando leva uns 22 ms pelo receptor) e tocar
quando não devia — roda desligada, perfil sem háptica, bateria no fim.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from logitune.actions.binding import WHEEL_OFF
from logitune.config import Settings
from logitune.hidpp.features.haptic import Waveform
from logitune.hidpp.notifications import ThumbWheelEvent, ThumbWheelStatus


class _Motor:
    def __init__(self) -> None:
        self.toques: list[int] = []

    def play_nowait(self, waveform: int) -> None:
        self.toques.append(waveform)


class _Roda:
    def set_state(self, **_kw):
        pass

    def get_info(self):
        return SimpleNamespace(native_resolution=20, diverted_resolution=120)


class _Mouse:
    name = "Mouse falso"

    def __init__(self, motor: bool = True) -> None:
        self.thumbwheel = _Roda()
        self.haptic = _Motor() if motor else None

    def __getattr__(self, _nome):
        return None


def _daemon(motor: bool = True):
    from logitune.config import Config
    from logitune.daemon.service import Daemon

    d = Daemon(Config(), _Mouse(motor))
    d._switcher.step = lambda *_a: None
    d._run = lambda *_a, **_k: None
    return d


#: Um detent inteiro: seis unidades na resolução desviada do MX Master 4.
_DETENT = ThumbWheelEvent(delta=6, status=ThumbWheelStatus.ACTIVE)


def _girar(d, vezes: int, relogio, passo: float) -> None:
    for _ in range(vezes):
        relogio[0] += passo
        d._handle_wheel(_DETENT)


@pytest.fixture
def relogio(monkeypatch):
    import logitune.daemon.service as servico

    agora = [1000.0]
    monkeypatch.setattr(servico.time, "monotonic", lambda: agora[0])
    return agora


class TestToque:
    def test_um_toque_por_detent_quando_lento(self, relogio):
        d = _daemon()
        d._setup_wheel(Settings(thumbwheel="window.switch_apps", wheel_haptics=True))
        _girar(d, 4, relogio, 0.2)
        assert d.device.haptic.toques == [int(Waveform.TICK)] * 4

    def test_giro_rapido_e_limitado(self, relogio):
        """Mais rápido que o enlace aguenta, os toques ficam espaçados."""
        d = _daemon()
        d._setup_wheel(Settings(thumbwheel="window.switch_apps", wheel_haptics=True))
        _girar(d, 20, relogio, 0.01)  # 100 detents por segundo, por 0,2 s
        assert 3 <= len(d.device.haptic.toques) <= 5

    def test_sem_haptica_no_perfil_nao_toca(self, relogio):
        d = _daemon()
        d._setup_wheel(Settings(thumbwheel="window.switch_apps"))
        _girar(d, 4, relogio, 0.2)
        assert d.device.haptic.toques == []

    def test_roda_desligada_nao_toca(self, relogio):
        d = _daemon()
        d._setup_wheel(Settings(thumbwheel=WHEEL_OFF, wheel_haptics=True))
        _girar(d, 4, relogio, 0.2)
        assert d.device.haptic.toques == []

    def test_bateria_baixa_silencia(self, relogio):
        d = _daemon()
        d._power.allows_haptics = lambda _dev: False
        d._setup_wheel(Settings(thumbwheel="window.switch_apps", wheel_haptics=True))
        _girar(d, 4, relogio, 0.2)
        assert d.device.haptic.toques == []

    def test_mouse_sem_motor_nao_estoura(self, relogio):
        d = _daemon(motor=False)
        d._setup_wheel(Settings(thumbwheel="window.switch_apps", wheel_haptics=True))
        _girar(d, 2, relogio, 0.2)

    def test_perfil_herda_a_haptica_do_global(self):
        efetivo = Settings().merged_with(Settings(wheel_haptics=True))
        assert efetivo.wheel_haptics is True
        assert Settings(wheel_haptics=False).merged_with(
            Settings(wheel_haptics=True)
        ).wheel_haptics is False


class TestSemEsperar:
    def test_manda_e_nao_le(self):
        """A resposta fica na fila: ninguém parou para esperá-la."""
        from logitune.hidpp.device import Hidpp20Device
        from logitune.hidpp.features.haptic import Haptic
        from tests.fake_transport import FakeTransport

        transporte = FakeTransport(
            features={0x0000: 0, 0x0001: 1, 0x19B0: 2},
            responses={(0x19B0, 0x04): bytes([0x00])},
        )
        dispositivo = Hidpp20Device(transporte, device_index=1)
        dispositivo.feature_index(0x19B0)  # a consulta do índice espera, e tudo bem
        escritos = len(transporte.written)

        Haptic(dispositivo).play_nowait(0)

        assert len(transporte.written) == escritos + 1
        assert transporte.written[-1][2:5] == bytes([2, 0x40 | 0x0D, 0])
        assert len(transporte._pending) == 1

    def test_play_nowait_so_escreve(self):
        from logitune.hidpp.features.haptic import Haptic

        enviados = []

        class _Dispositivo:
            def send(self, feature_id, function, params=b"", **_kw):
                enviados.append((feature_id, function, bytes(params)))

            def supports(self, _feature_id):
                return True

        Haptic(_Dispositivo()).play_nowait(0)
        assert enviados == [(0x19B0, 0x04, b"\x00")]

    def test_padrao_fora_da_faixa(self):
        from logitune.hidpp.features.haptic import Haptic

        with pytest.raises(ValueError):
            Haptic(SimpleNamespace(send=None, supports=lambda _f: True)).play_nowait(99)


def test_resumo_do_perfil():
    from logitune.daemon.summary import describe_changes

    assert describe_changes(Settings(), Settings(wheel_haptics=True)) == [
        "Haptic feedback: on"
    ]


# -- no editor ----------------------------------------------------------------

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw

    Adw.init()
    _tem_gtk = True
except (ImportError, ValueError):  # pragma: no cover - depende do ambiente
    _tem_gtk = False


@pytest.mark.skipif(not _tem_gtk, reason="precisa do PyGObject com GTK4 e libadwaita")
class TestEditor:
    def _editor(self, inicial, haptica=(None, None), motor=True, perfil=None):
        from logitune.ui.wheel_dialog import WheelDialog

        gravado = []
        dialogo = WheelDialog(
            lambda: inicial,
            lambda _v: None,
            profile=perfil,
            haptics=((lambda: haptica), gravado.append) if motor else None,
        )
        return dialogo, gravado

    @staticmethod
    def _interruptores(dialogo):
        achados = []

        def andar(w):
            if isinstance(w, Adw.SwitchRow):
                achados.append(w)
            filho = w.get_first_child()
            while filho is not None:
                andar(filho)
                filho = filho.get_next_sibling()

        andar(dialogo._page)
        return achados

    def test_aparece_no_alternador(self):
        dialogo, _ = self._editor("window.switch_apps")
        assert len(self._interruptores(dialogo)) == 1

    def test_nao_aparece_na_rolagem(self):
        dialogo, _ = self._editor(None)
        assert self._interruptores(dialogo) == []

    def test_nao_aparece_desligada(self):
        dialogo, _ = self._editor(WHEEL_OFF)
        assert self._interruptores(dialogo) == []

    def test_nao_aparece_sem_motor(self):
        dialogo, _ = self._editor("window.switch_apps", motor=False)
        assert self._interruptores(dialogo) == []

    def test_perfil_mostra_o_valor_herdado_e_grava_o_proprio(self):
        dialogo, gravado = self._editor(
            "window.switch_apps", haptica=(None, True), perfil="Diablo"
        )
        (interruptor,) = self._interruptores(dialogo)
        assert interruptor.get_active() is True
        interruptor.set_active(False)
        assert gravado == [False]
