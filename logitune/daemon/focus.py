# SPDX-License-Identifier: GPL-3.0-or-later
"""Descobre qual janela está em foco.

No X11 dá para saber isso sem custo: o gerenciador de janelas mantém a
propriedade ``_NET_ACTIVE_WINDOW`` na janela raiz e nos avisa quando ela muda.
Ficamos parados no descritor do X até chegar um evento — nada de polling.

No Wayland não existe equivalente acessível a um cliente comum: a política de
segurança do protocolo esconde as janelas das outras aplicações. Só o próprio
compositor sabe. No GNOME, a extensão que acompanha o projeto
(``packaging/gnome-shell/``) roda dentro do shell e repassa a janela em foco
por D-Bus. Em outro compositor Wayland o observador se declara indisponível e
o daemon roda só com o perfil padrão.

Os dois caminhos expõem a mesma coisa ao daemon: um descritor para o
``select``, ``drain_events`` para saber se o foco mudou e ``current`` para ler
a janela.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: Onde a extensão do GNOME Shell publica o foco. Precisa bater com
#: ``packaging/gnome-shell/*/extension.js``.
SHELL_BUS_NAME = "io.github.renangraciano.LogiTuneLinux.Shell"
SHELL_OBJECT_PATH = "/io/github/renangraciano/LogiTuneLinux/Focus"
SHELL_INTERFACE = "io.github.renangraciano.LogiTuneLinux.Focus"
SHELL_EXTENSION_UUID = "logi-tune-linux@renangraciano.github.io"


@dataclass(frozen=True)
class Window:
    """A janela em foco."""

    wm_class: str
    title: str

    def __str__(self) -> str:
        """Só a classe da janela, nunca o título.

        O título é o que a pessoa está lendo, escrevendo ou pesquisando neste
        instante — e o daemon registra a janela em foco a cada troca. Um log
        que guarda títulos vira um histórico de navegação no journal, que é
        exatamente o que costuma ser anexado a um relato de bug.

        O título continua disponível para as regras de perfil e para o modo de
        depuração, onde quem ligou sabe o que está vendo.
        """
        return self.wm_class or "?"

    @property
    def detailed(self) -> str:
        """Classe e título, para depuração explícita."""
        return f"{self.wm_class or '?'} — {self.title or '(sem título)'}"


def session_type() -> str:
    return os.environ.get("XDG_SESSION_TYPE", "").casefold()


def is_gnome() -> bool:
    """Se a sessão é do GNOME (o Ubuntu anuncia ``ubuntu:GNOME``)."""
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "")
    return "gnome" in [d.casefold() for d in desktops.split(":")]


def _private_session_bus():
    """Uma conexão própria com o barramento de sessão.

    ``Gio.bus_get_sync`` devolve uma conexão compartilhada pelo processo
    inteiro, criada na primeira chamada e nunca fechada. Uma conexão própria
    fecha junto com quem a abriu e não depende de quem chegou antes — foi o
    que fez o teste de integração enxergar o barramento errado.
    """
    from gi.repository import Gio

    endereco = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
    return Gio.DBusConnection.new_for_address_sync(
        endereco,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None,
        None,
    )


def shell_extension_active() -> bool | None:
    """Se a extensão do GNOME Shell está publicando o foco agora.

    ``None`` quando não dá para perguntar (sem python3-gi ou sem barramento
    de sessão) — o doctor precisa distinguir isso de "não está ativa".
    """
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except (ImportError, ValueError):
        return None
    bus = None
    try:
        bus = _private_session_bus()
        resposta = bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "NameHasOwner",
            GLib.Variant("(s)", (SHELL_BUS_NAME,)),
            GLib.VariantType.new("(b)"),
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )
    except GLib.Error:
        return None
    finally:
        if bus is not None:
            bus.close_sync(None)
    return bool(resposta.unpack()[0])


class FocusWatcher:
    """Observa trocas de janela ativa, escolhendo o caminho pela sessão."""

    def __init__(self) -> None:
        self._backend: _X11Focus | ShellFocus | None = None
        #: Quem recebe perfil, mouse e mudanças para o painel do GNOME. No
        #: Wayland é o próprio backend; no GNOME sobre X11, uma conexão à
        #: parte com a extensão, só para isso.
        self._publisher: ShellFocus | None = None

    @staticmethod
    def session_type() -> str:
        return session_type()

    def open(self) -> bool:
        """Começa a observar. Devolve ``False`` se não der para saber o foco."""
        if session_type() == "wayland":
            if not is_gnome():
                logger.warning(
                    "Sessão Wayland fora do GNOME: o protocolo não deixa um "
                    "aplicativo comum saber qual janela está em foco, então os "
                    "perfis por aplicação ficam desativados."
                )
                return False
            backend: _X11Focus | ShellFocus = ShellFocus()
        else:
            backend = _X11Focus()

        if not backend.open():
            return False
        self._backend = backend

        if isinstance(backend, ShellFocus):
            self._publisher = backend
        elif is_gnome():
            # No X11 o foco vem direto do servidor X e não precisa da extensão.
            # O painel precisa: sem ela o ícone não sabe perfil nem mouse.
            # Uma extensão ausente aqui não é problema, só deixa o painel
            # quieto — por isso sem aviso.
            painel = ShellFocus(only_publish=True)
            if painel.open():
                self._publisher = painel
        return True

    def close(self) -> None:
        if self._publisher is not None and self._publisher is not self._backend:
            self._publisher.close()
        self._publisher = None
        if self._backend is not None:
            self._backend.close()
            self._backend = None

    @property
    def fileno(self) -> int | None:
        return self._backend.fileno if self._backend is not None else None

    def current(self) -> Window | None:
        return self._backend.current() if self._backend is not None else None

    def drain_events(self) -> bool:
        return self._backend.drain_events() if self._backend is not None else False

    def publish_profile(self, name: str) -> None:
        """Avisa quem mostra o perfil ativo; fora do GNOME ninguém mostra."""
        publicar = getattr(self._publisher, "publish_profile", None)
        if publicar is not None:
            publicar(name)

    def publish_changes(self, linhas: list[str]) -> None:
        """Avisa quem mostra o que o perfil muda; fora do GNOME ninguém mostra."""
        publicar = getattr(self._publisher, "publish_changes", None)
        if publicar is not None:
            publicar(linhas)

    def publish_battery(self, percentage: int | None, charging: bool) -> None:
        """Avisa quem mostra a carga do mouse; fora do GNOME ninguém mostra."""
        publicar = getattr(self._publisher, "publish_battery", None)
        if publicar is not None:
            publicar(percentage, charging)

    def publish_device(self, name: str) -> None:
        """Avisa quem mostra o nome do mouse; fora do GNOME ninguém mostra."""
        publicar = getattr(self._publisher, "publish_device", None)
        if publicar is not None:
            publicar(name)


# -- X11 -------------------------------------------------------------------


class _X11Focus:
    """Lê ``_NET_ACTIVE_WINDOW`` direto do servidor X."""

    def __init__(self) -> None:
        self._display = None
        self._root = None
        self._atom_active = None
        self._atom_name = None
        self._atom_utf8 = None

    def open(self) -> bool:
        try:
            from Xlib import X, display
            from Xlib.error import DisplayError
        except ImportError:
            logger.warning(
                "python-xlib não encontrado; perfis por aplicação desativados. "
                "Instale com: sudo apt install python3-xlib"
            )
            return False

        try:
            self._display = display.Display()
        except (DisplayError, OSError) as exc:
            logger.warning("não foi possível conectar ao servidor X: %s", exc)
            return False

        self._root = self._display.screen().root
        self._atom_active = self._display.intern_atom("_NET_ACTIVE_WINDOW")
        self._atom_name = self._display.intern_atom("_NET_WM_NAME")
        self._atom_utf8 = self._display.intern_atom("UTF8_STRING")
        # Só nos interessam mudanças de propriedade na janela raiz.
        self._root.change_attributes(event_mask=X.PropertyChangeMask)
        self._display.flush()
        return True

    def close(self) -> None:
        if self._display is not None:
            self._display.close()
            self._display = None

    @property
    def fileno(self) -> int | None:
        return self._display.fileno() if self._display is not None else None

    def _window_title(self, window) -> str:
        try:
            prop = window.get_full_property(self._atom_name, self._atom_utf8)
            if prop and prop.value:
                value = prop.value
                if isinstance(value, bytes):
                    return value.decode("utf-8", errors="replace")
                return str(value)
            return window.get_wm_name() or ""
        except Exception:  # noqa: BLE001 - a janela pode sumir no meio
            return ""

    def current(self) -> Window | None:
        """Lê a janela em foco agora."""
        if self._display is None:
            return None
        try:
            prop = self._root.get_full_property(self._atom_active, 0)
            if not prop or not prop.value:
                return None
            window = self._display.create_resource_object("window", prop.value[0])
            wm_class = window.get_wm_class()
            # get_wm_class devolve (instância, classe); a instância é o que
            # costuma bater com o nome do executável.
            name = wm_class[0] if wm_class else ""
            return Window(wm_class=name, title=self._window_title(window))
        except Exception as exc:  # noqa: BLE001 - janelas somem entre chamadas
            logger.debug("não consegui ler a janela ativa: %s", exc)
            return None

    def drain_events(self) -> bool:
        """Consome os eventos X pendentes. Devolve ``True`` se o foco mudou."""
        if self._display is None:
            return False
        changed = False
        for _ in range(self._display.pending_events()):
            event = self._display.next_event()
            if getattr(event, "atom", None) == self._atom_active:
                changed = True
        return changed


# -- GNOME Shell (Wayland) -------------------------------------------------


def window_from_shell(wm_class: str, instance: str, title: str) -> Window | None:
    """Monta a janela a partir do que a extensão manda.

    Prefere a instância, como no X11, para que um perfil criado numa sessão
    sirva na outra. Uma janela Wayland nativa às vezes só tem a classe (o
    ``app_id``), e aí é ela que vale. Tudo vazio quer dizer nenhuma janela em
    foco — a visão de atividades, uma área de trabalho vazia.
    """
    name = instance or wm_class
    if not name and not title:
        return None
    return Window(wm_class=name, title=title)


class ShellFocus:
    """Recebe o foco da extensão do GNOME Shell por D-Bus.

    O daemon espera num ``select`` e não tem laço do GLib. Então o D-Bus roda
    numa thread própria, com um ``GMainContext`` só dela, e cada troca de foco
    escreve um byte num pipe. O lado de leitura do pipe é o descritor que o
    daemon observa — o mesmo papel do socket do X no outro caminho.

    A extensão pode aparecer depois do daemon (o serviço sobe no login, às
    vezes antes do shell carregar as extensões) ou sumir e voltar (desligada e
    religada). Por isso o nome é vigiado, e não consultado uma vez só.
    """

    def __init__(self, *, only_publish: bool = False) -> None:
        #: Só alimenta o painel (GNOME sobre X11, onde o foco vem do X). Aí a
        #: falta da extensão não desativa perfil nenhum e não merece aviso.
        self._only_publish = only_publish
        self._read_fd: int | None = None
        self._write_fd: int | None = None
        self._lock = threading.Lock()
        self._window: Window | None = None
        self._thread: threading.Thread | None = None
        self._loop = None
        self._context = None
        self._bus = None
        self._warned_missing = False
        #: Perfil que a extensão deve mostrar; vazio é o padrão (nada a mostrar).
        self._profile = ""
        #: Nome do mouse, para a extensão mostrar no painel. ``None`` é "ainda
        #: não sei" e não manda nada; ``""`` é "nenhum mouse" e manda, para o
        #: painel dizer isso em vez de achar que o serviço parou.
        self._device_name: str | None = None
        #: O que o perfil atual muda em relação ao padrão, já em texto.
        self._changes: list[str] = []
        #: ``(porcento, carregando)`` para o tooltip; porcento -1 quando o
        #: mouse só informa um nível grosseiro. ``None``: ainda não lido.
        self._battery: tuple[int, bool] | None = None
        self._extension_present = False

    # -- ciclo de vida -------------------------------------------------

    def open(self) -> bool:
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
        except (ImportError, ValueError):
            logger.warning(
                "python3-gi não encontrado; perfis por aplicação desativados. "
                "Instale com: sudo apt install python3-gi"
            )
            return False

        self._read_fd, self._write_fd = os.pipe()
        os.set_blocking(self._read_fd, False)
        os.set_blocking(self._write_fd, False)

        context = GLib.MainContext.new()
        self._context = context
        self._loop = GLib.MainLoop.new(context, False)
        pronto = threading.Event()
        falha: list[Exception] = []

        def run() -> None:
            context.push_thread_default()
            assinatura = vigia = None
            bus = None
            try:
                bus = _private_session_bus()
                self._bus = bus
                # Assinar antes de vigiar o nome: uma troca de foco entre as
                # duas chamadas não se perde.
                assinatura = bus.signal_subscribe(
                    SHELL_BUS_NAME,
                    SHELL_INTERFACE,
                    "FocusChanged",
                    SHELL_OBJECT_PATH,
                    None,
                    Gio.DBusSignalFlags.NONE,
                    self._on_signal,
                )
                vigia = Gio.bus_watch_name_on_connection(
                    bus,
                    SHELL_BUS_NAME,
                    Gio.BusNameWatcherFlags.NONE,
                    self._on_appeared,
                    self._on_vanished,
                )
            except GLib.Error as exc:
                falha.append(exc)
            finally:
                pronto.set()

            if not falha:
                self._loop.run()

            if vigia is not None:
                Gio.bus_unwatch_name(vigia)
            if bus is not None:
                if assinatura is not None:
                    bus.signal_unsubscribe(assinatura)
                self._bus = None
                bus.close_sync(None)
            context.pop_thread_default()

        self._thread = threading.Thread(target=run, name="logitune-focus", daemon=True)
        self._thread.start()
        pronto.wait(timeout=5)

        if falha:
            logger.warning("sem acesso ao barramento de sessão: %s", falha[0])
            self.close()
            return False
        return True

    def close(self) -> None:
        if self._loop is not None:
            self._loop.quit()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        self._loop = None
        self._context = None
        for fd in (self._read_fd, self._write_fd):
            if fd is not None:
                os.close(fd)
        self._read_fd = self._write_fd = None

    # -- o que o daemon usa --------------------------------------------

    @property
    def fileno(self) -> int | None:
        return self._read_fd

    def current(self) -> Window | None:
        with self._lock:
            return self._window

    def drain_events(self) -> bool:
        if self._read_fd is None:
            return False
        changed = False
        while True:
            try:
                dados = os.read(self._read_fd, 4096)
            except BlockingIOError:
                break
            if not dados:
                break
            changed = True
        return changed

    def publish_profile(self, name: str) -> None:
        """Diz à extensão qual perfil vale agora; vazio é o padrão.

        Chamado da thread do daemon. A conexão pertence à thread do D-Bus,
        então o envio é agendado no contexto dela em vez de feito daqui.
        """
        with self._lock:
            self._profile = name
        self._schedule(self._send_profile)

    def publish_device(self, name: str) -> None:
        """Diz à extensão o nome do mouse, ou ``""`` quando não há mouse."""
        with self._lock:
            self._device_name = name
        self._schedule(self._send_device)

    def publish_changes(self, linhas: list[str]) -> None:
        """Diz à extensão o que o perfil atual muda, para o tooltip."""
        with self._lock:
            self._changes = list(linhas)
        self._schedule(self._send_changes)

    def publish_battery(self, percentage: int | None, charging: bool) -> None:
        """Diz à extensão a carga do mouse, para o tooltip."""
        with self._lock:
            self._battery = (-1 if percentage is None else percentage, charging)
        self._schedule(self._send_battery)

    def _schedule(self, envio) -> None:
        """Roda ``envio`` na thread do D-Bus, dona da conexão."""
        from gi.repository import GLib

        if self._context is None:
            return
        fonte = GLib.idle_source_new()
        fonte.set_callback(lambda *_: envio() or False)
        fonte.attach(self._context)

    # -- chamado na thread do D-Bus ------------------------------------

    def _send_profile(self) -> None:
        with self._lock:
            nome = self._profile
        self._call_extension("ShowProfile", "(s)", (nome,))

    def _send_device(self) -> None:
        with self._lock:
            nome = self._device_name
        if nome is not None:
            self._call_extension("SetDevice", "(s)", (nome,))

    def _send_battery(self) -> None:
        with self._lock:
            bateria = self._battery
        if bateria is not None:
            self._call_extension("SetBattery", "(ib)", bateria)

    def _send_changes(self) -> None:
        with self._lock:
            linhas = list(self._changes)
        self._call_extension("ShowChanges", "(as)", (linhas,))

    def _call_extension(self, metodo: str, assinatura: str, valores: tuple) -> None:
        if self._bus is None or not self._extension_present:
            return
        from gi.repository import Gio, GLib

        def resposta(source, result) -> None:
            try:
                source.call_finish(result)
            except GLib.Error as exc:
                # Uma extensão mais antiga não tem o método; o foco segue
                # funcionando, só o painel mostra menos.
                logger.debug("a extensão não aceitou %s: %s", metodo, exc.message)

        self._bus.call(
            SHELL_BUS_NAME,
            SHELL_OBJECT_PATH,
            SHELL_INTERFACE,
            metodo,
            GLib.Variant(assinatura, valores),
            None,
            Gio.DBusCallFlags.NONE,
            2000,
            None,
            resposta,
        )

    def set_window(self, window: Window | None) -> None:
        """Guarda a janela e acorda o daemon."""
        with self._lock:
            self._window = window
        if self._write_fd is None:
            return
        try:
            os.write(self._write_fd, b"\0")
        except BlockingIOError:
            # Pipe cheio: o daemon já tem o que ler, e vai ler o estado atual.
            pass

    def _on_signal(self, _conn, _sender, _path, _iface, _signal, params) -> None:
        self.set_window(window_from_shell(*params.unpack()))

    def _on_appeared(self, conn, _name, _owner) -> None:
        from gi.repository import Gio, GLib

        if self._only_publish:
            logger.info("extensão do GNOME Shell encontrada; painel ativo")
        else:
            logger.info("extensão do GNOME Shell encontrada; perfis por aplicação ativos")
        self._warned_missing = False
        self._extension_present = True
        # Uma extensão que acabou de (re)aparecer não sabe o mouse nem o perfil
        # atual, e o daemon só avisa quando eles mudam.
        self._send_device()
        self._send_battery()
        self._send_changes()
        self._send_profile()

        def resposta(source, result) -> None:
            try:
                valores = source.call_finish(result).unpack()
            except GLib.Error as exc:
                logger.warning("a extensão não respondeu: %s", exc.message)
                return
            self.set_window(window_from_shell(*valores))

        conn.call(
            SHELL_BUS_NAME,
            SHELL_OBJECT_PATH,
            SHELL_INTERFACE,
            "GetFocus",
            None,
            GLib.VariantType.new("(sss)"),
            Gio.DBusCallFlags.NONE,
            2000,
            None,
            resposta,
        )

    def _on_vanished(self, _conn, _name) -> None:
        self._extension_present = False
        if not self._warned_missing and not self._only_publish:
            logger.warning(
                "extensão do GNOME Shell não está ativa; perfis por aplicação "
                "esperando por ela. Ative com: gnome-extensions enable %s",
                SHELL_EXTENSION_UUID,
            )
            self._warned_missing = True
        # Sem quem diga o foco, volta ao padrão em vez de ficar preso no
        # perfil da última janela conhecida.
        self.set_window(None)
