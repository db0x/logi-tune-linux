# SPDX-License-Identifier: GPL-3.0-or-later
"""Testes da observação de foco.

O caminho do X11 depende de um servidor X e fica para o teste manual. O do
GNOME Shell dá para exercitar de verdade: um barramento D-Bus privado e um
objeto que faz o papel da extensão, publicando a mesma interface.
"""

from __future__ import annotations

import os
import select
import shutil
import subprocess
import threading
import time

import pytest

from logitune.daemon import focus
from logitune.daemon.focus import (
    SHELL_BUS_NAME,
    SHELL_INTERFACE,
    SHELL_OBJECT_PATH,
    FocusWatcher,
    ShellFocus,
    Window,
    window_from_shell,
)


class TestJanelaDaExtensao:
    def test_prefere_a_instancia_como_no_x11(self):
        assert window_from_shell("Code", "code", "x").wm_class == "code"

    def test_janela_wayland_so_com_classe(self):
        assert window_from_shell("org.gnome.Nautilus", "", "Pasta").wm_class == (
            "org.gnome.Nautilus"
        )

    def test_tudo_vazio_e_nenhuma_janela(self):
        assert window_from_shell("", "", "") is None

    def test_o_titulo_vem_junto(self):
        assert window_from_shell("firefox", "", "Notícias").title == "Notícias"


class TestEscolhaDoCaminho:
    def test_wayland_fora_do_gnome_fica_indisponivel(self, monkeypatch):
        monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
        assert FocusWatcher().open() is False

    @pytest.mark.parametrize("desktop", ["GNOME", "ubuntu:GNOME", "gnome"])
    def test_wayland_no_gnome_usa_a_extensao(self, monkeypatch, desktop):
        monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", desktop)
        escolhido = []
        monkeypatch.setattr(ShellFocus, "open", lambda self: escolhido.append(self) or True)
        watcher = FocusWatcher()
        assert watcher.open() is True
        assert isinstance(escolhido[0], ShellFocus)

    def test_x11_usa_o_xlib(self, monkeypatch):
        monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
        escolhido = []
        monkeypatch.setattr(
            focus._X11Focus, "open", lambda self: escolhido.append(self) or True
        )
        watcher = FocusWatcher()
        assert watcher.open() is True
        assert isinstance(escolhido[0], focus._X11Focus)
        assert watcher._publisher is None, "fora do GNOME não há painel para avisar"


class TestPainelNoGnomeSobreX11:
    """No X11 o foco vem do servidor X; a extensão só alimenta o painel.

    Antes o daemon nem falava com ela no X11, e o ícone ficava sem perfil,
    sem mouse e sem mudanças — embora o mouse fizesse tudo certo.
    """

    @pytest.fixture
    def watcher(self, monkeypatch):
        monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
        monkeypatch.setattr(focus._X11Focus, "open", lambda self: True)
        abertos = []
        monkeypatch.setattr(ShellFocus, "open", lambda self: abertos.append(self) or True)
        monkeypatch.setattr(ShellFocus, "close", lambda self: None)
        w = FocusWatcher()
        assert w.open() is True
        return w, abertos

    def test_foco_continua_vindo_do_x(self, watcher):
        w, _abertos = watcher
        assert isinstance(w._backend, focus._X11Focus)

    def test_painel_recebe_por_uma_conexao_a_parte(self, watcher):
        w, abertos = watcher
        (painel,) = abertos
        assert w._publisher is painel
        assert painel._only_publish is True

    def test_perfil_mouse_e_mudancas_vao_para_o_painel(self, watcher, monkeypatch):
        w, _abertos = watcher
        recebidos = []
        monkeypatch.setattr(w._publisher, "publish_profile", lambda n: recebidos.append(("perfil", n)))
        monkeypatch.setattr(w._publisher, "publish_device", lambda n: recebidos.append(("mouse", n)))
        monkeypatch.setattr(w._publisher, "publish_changes", lambda l: recebidos.append(("mudanças", l)))
        w.publish_device("MX Master 4")
        w.publish_changes(["DPI: 1600"])
        w.publish_profile("Jogo")
        assert recebidos == [
            ("mouse", "MX Master 4"), ("mudanças", ["DPI: 1600"]), ("perfil", "Jogo")
        ]

    def test_wayland_usa_o_proprio_backend(self, monkeypatch):
        monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
        monkeypatch.setattr(ShellFocus, "open", lambda self: True)
        w = FocusWatcher()
        assert w.open() is True
        assert w._publisher is w._backend


class TestAvisoPeloPipe:
    """O daemon só acorda pelo descritor; sem byte no pipe, a troca se perde."""

    @pytest.fixture
    def shell(self):
        s = ShellFocus()
        s._read_fd, s._write_fd = os.pipe()
        os.set_blocking(s._read_fd, False)
        os.set_blocking(s._write_fd, False)
        yield s
        s.close()

    def test_sem_troca_nada_para_ler(self, shell):
        assert shell.drain_events() is False

    def test_troca_acorda_e_entrega_a_janela(self, shell):
        janela = Window("code", "main.py")
        shell.set_window(janela)
        pronto, _, _ = select.select([shell.fileno], [], [], 0)
        assert pronto == [shell.fileno]
        assert shell.drain_events() is True
        assert shell.current() == janela
        assert shell.drain_events() is False

    def test_rajada_de_trocas_entrega_a_ultima(self, shell):
        for nome in ("a", "b", "c"):
            shell.set_window(Window(nome, ""))
        assert shell.drain_events() is True
        assert shell.current() == Window("c", "")

    def test_pipe_cheio_nao_estoura(self, shell):
        for _ in range(100_000):
            shell.set_window(Window("x", ""))
        assert shell.current() == Window("x", "")


# -- integração com um barramento de verdade ---------------------------------

# Só esta parte precisa do python3-gi. Um importorskip no topo do módulo
# pularia também os testes acima, e a CI (sem gi) não rodaria nenhum.
try:
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
except (ImportError, ValueError):  # pragma: no cover - depende do sistema
    Gio = GLib = None

_XML = f"""
<node>
  <interface name="{SHELL_INTERFACE}">
    <method name="GetFocus">
      <arg type="s" direction="out"/><arg type="s" direction="out"/>
      <arg type="s" direction="out"/>
    </method>
    <signal name="FocusChanged">
      <arg type="s"/><arg type="s"/><arg type="s"/>
    </signal>
    <method name="ShowProfile">
      <arg type="s" direction="in"/>
    </method>
    <method name="SetDevice">
      <arg type="s" direction="in"/>
    </method>
    <method name="ShowChanges">
      <arg type="as" direction="in"/>
    </method>
    <property name="Version" type="u" access="read"/>
  </interface>
</node>
"""


class _ExtensaoFalsa:
    """Faz o papel da extensão: publica o foco no barramento, numa thread."""

    def __init__(self, address: str, inicial: tuple[str, str, str]) -> None:
        self.foco = inicial
        #: Nomes recebidos por ShowProfile, na ordem.
        self.perfis: list[str] = []
        #: Nomes recebidos por SetDevice.
        self.mouses: list[str] = []
        #: Listas recebidas por ShowChanges.
        self.mudancas: list[list[str]] = []
        self._address = address
        self._context = GLib.MainContext.new()
        self._loop = GLib.MainLoop.new(self._context, False)
        self._pronto = threading.Event()
        self._conn = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        assert self._pronto.wait(5), "a extensão falsa não subiu"

    def _run(self) -> None:
        self._context.push_thread_default()
        self._conn = Gio.DBusConnection.new_for_address_sync(
            self._address,
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
            | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None,
            None,
        )
        info = Gio.DBusNodeInfo.new_for_xml(_XML).interfaces[0]
        self._conn.register_object(SHELL_OBJECT_PATH, info, self._chamada, None, None)
        self._conn.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "RequestName", GLib.Variant("(su)", (SHELL_BUS_NAME, 0)),
            None, Gio.DBusCallFlags.NONE, -1, None,
        )
        self._pronto.set()
        self._loop.run()
        self._conn.close_sync(None)
        self._context.pop_thread_default()

    def _chamada(self, _c, _s, _p, _i, metodo, params, invocacao) -> None:
        if metodo == "ShowChanges":
            self.mudancas.append(params.unpack()[0])
            invocacao.return_value(None)
            return
        if metodo in ("ShowProfile", "SetDevice"):
            destino = self.perfis if metodo == "ShowProfile" else self.mouses
            destino.append(params.unpack()[0])
            invocacao.return_value(None)
            return
        assert metodo == "GetFocus"
        invocacao.return_value(GLib.Variant("(sss)", self.foco))

    def trocar(self, foco: tuple[str, str, str]) -> None:
        self.foco = foco
        self._conn.emit_signal(
            None, SHELL_OBJECT_PATH, SHELL_INTERFACE, "FocusChanged",
            GLib.Variant("(sss)", foco),
        )

    def parar(self) -> None:
        self._loop.quit()
        self._thread.join(2)


def _esperar_troca(shell: ShellFocus, timeout: float = 3.0) -> bool:
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        pronto, _, _ = select.select([shell.fileno], [], [], 0.1)
        if pronto and shell.drain_events():
            return True
    return False


@pytest.fixture
def barramento(monkeypatch):
    """Um dbus-daemon só deste teste.

    Não é o ``Gio.TestDBus`` de propósito: ao ser destruído ele espera até
    30 s pela conexão compartilhada do processo, que outro teste (o GTK, o
    dconf) pode ter aberto — e a suíte inteira ficava meio minuto parada.
    """
    if shutil.which("dbus-daemon") is None:
        pytest.skip("precisa do dbus-daemon")
    daemon = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--print-address"],
        stdout=subprocess.PIPE,
        text=True,
    )
    endereco = daemon.stdout.readline().strip()
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", endereco)
    yield endereco
    daemon.terminate()
    daemon.wait(5)


@pytest.mark.skipif(Gio is None, reason="precisa do python3-gi")
class TestIntegracaoDBus:
    def test_le_o_foco_quando_a_extensao_ja_esta_la(self, barramento):
        ext = _ExtensaoFalsa(barramento, ("Code", "code", "main.py"))
        shell = ShellFocus()
        try:
            assert shell.open()
            assert _esperar_troca(shell)
            assert shell.current() == Window("code", "main.py")
        finally:
            shell.close()
            ext.parar()

    def test_acompanha_as_trocas(self, barramento):
        ext = _ExtensaoFalsa(barramento, ("", "", ""))
        shell = ShellFocus()
        try:
            assert shell.open()
            _esperar_troca(shell)
            ext.trocar(("firefox", "", "Notícias"))
            assert _esperar_troca(shell)
            assert shell.current() == Window("firefox", "Notícias")
        finally:
            shell.close()
            ext.parar()

    def test_extensao_que_chega_depois(self, barramento):
        """O daemon sobe no login, às vezes antes do shell ligar a extensão."""
        shell = ShellFocus()
        try:
            assert shell.open()
            _esperar_troca(shell)  # o aviso de "sumiu" no começo
            assert shell.current() is None
            ext = _ExtensaoFalsa(barramento, ("gimp", "gimp", "Imagem"))
            try:
                assert _esperar_troca(shell)
                assert shell.current() == Window("gimp", "Imagem")
            finally:
                ext.parar()
        finally:
            shell.close()

    def test_extensao_que_some_volta_ao_padrao(self, barramento):
        ext = _ExtensaoFalsa(barramento, ("code", "code", ""))
        shell = ShellFocus()
        try:
            assert shell.open()
            assert _esperar_troca(shell)
            assert shell.current() is not None
            ext.parar()
            assert _esperar_troca(shell)
            assert shell.current() is None
        finally:
            shell.close()


def _esperar(condicao, timeout: float = 3.0) -> bool:
    fim = time.monotonic() + timeout
    while time.monotonic() < fim:
        if condicao():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.skipif(Gio is None, reason="precisa do python3-gi")
class TestPerfilNoPainel:
    """O daemon conta à extensão qual perfil vale, para o indicador do painel."""

    def test_o_perfil_chega_na_extensao(self, barramento):
        ext = _ExtensaoFalsa(barramento, ("", "", ""))
        shell = ShellFocus()
        try:
            assert shell.open()
            assert _esperar_troca(shell)
            shell.publish_profile("Diablo")
            assert _esperar(lambda: ext.perfis[-1:] == ["Diablo"])
            shell.publish_profile("")
            assert _esperar(lambda: ext.perfis[-1:] == [""])
        finally:
            shell.close()
            ext.parar()

    def test_extensao_que_chega_depois_recebe_o_perfil_atual(self, barramento):
        """O daemon só avisa quando o perfil muda; quem chega tarde precisa ouvir."""
        shell = ShellFocus()
        try:
            assert shell.open()
            _esperar_troca(shell)
            shell.publish_profile("Editor")
            ext = _ExtensaoFalsa(barramento, ("code", "code", ""))
            try:
                assert _esperar(lambda: "Editor" in ext.perfis)
            finally:
                ext.parar()
        finally:
            shell.close()

    def test_o_nome_do_mouse_chega_na_extensao(self, barramento):
        ext = _ExtensaoFalsa(barramento, ("", "", ""))
        shell = ShellFocus()
        try:
            assert shell.open()
            assert _esperar_troca(shell)
            shell.publish_device("MX Master 4")
            assert _esperar(lambda: ext.mouses[-1:] == ["MX Master 4"])
        finally:
            shell.close()
            ext.parar()

    def test_extensao_que_chega_depois_recebe_o_mouse(self, barramento):
        shell = ShellFocus()
        try:
            assert shell.open()
            _esperar_troca(shell)
            shell.publish_device("MX Master 4")
            ext = _ExtensaoFalsa(barramento, ("", "", ""))
            try:
                assert _esperar(lambda: "MX Master 4" in ext.mouses)
            finally:
                ext.parar()
        finally:
            shell.close()

    def test_as_mudancas_chegam_na_extensao(self, barramento):
        ext = _ExtensaoFalsa(barramento, ("", "", ""))
        shell = ShellFocus()
        try:
            assert shell.open()
            assert _esperar_troca(shell)
            shell.publish_changes(["DPI: 3200 → 1600", "Back → Hold a key: Alt"])
            assert _esperar(
                lambda: ext.mudancas[-1:] == [["DPI: 3200 → 1600", "Back → Hold a key: Alt"]]
            )
            shell.publish_changes([])
            assert _esperar(lambda: ext.mudancas[-1:] == [[]])
        finally:
            shell.close()
            ext.parar()

    def test_so_painel_sem_extensao_nao_avisa(self, barramento, caplog):
        """No X11 os perfis funcionam sem a extensão; avisar seria alarme falso."""
        import logging

        shell = ShellFocus(only_publish=True)
        try:
            with caplog.at_level(logging.WARNING, logger="logitune.daemon.focus"):
                assert shell.open()
                _esperar_troca(shell)
            assert not [r for r in caplog.records if "não está ativa" in r.getMessage()]
        finally:
            shell.close()

    def test_sem_extensao_nao_estoura(self, barramento):
        shell = ShellFocus()
        try:
            assert shell.open()
            shell.publish_profile("Qualquer")
            time.sleep(0.1)
        finally:
            shell.close()


class _MouseSemRecursos:
    """Um mouse sem nenhuma feature: aplicar um perfil não toca em nada."""

    name = "Mouse falso"

    def __getattr__(self, _nome):
        return None


class TestDaemonAvisaOPerfil:
    @pytest.fixture
    def daemon(self):
        from logitune.config import Config, Match, Profile
        from logitune.daemon.service import Daemon

        config = Config(profiles=[Profile(name="Jogo", match=Match(wm_class=["vdiablo"]))])
        d = Daemon(config, _MouseSemRecursos())
        publicados: list[str] = []
        d.focus.publish_profile = publicados.append
        d.mudancas = []
        d.focus.publish_changes = d.mudancas.append
        return d, publicados

    def test_perfil_de_aplicacao_tem_nome(self, daemon):
        d, publicados = daemon
        d._apply_for_window(Window("vDiablo", ""))
        assert publicados == ["Jogo"]

    def test_perfil_padrao_vai_vazio(self, daemon):
        d, publicados = daemon
        d._apply_for_window(Window("vDiablo", ""))
        d._apply_for_window(Window("code", ""))
        assert publicados == ["Jogo", ""]

    def test_mudancas_vao_junto_e_somem_no_padrao(self, daemon):
        from logitune.config import Settings

        d, _publicados = daemon
        d.config.profiles[0].settings = Settings(dpi=1600)
        d._apply_for_window(Window("vDiablo", ""))
        d._apply_for_window(Window("code", ""))
        assert d.mudancas == [["Pointer speed (DPI): 1600"], []]

    def test_mesmo_perfil_nao_repete(self, daemon):
        d, publicados = daemon
        d._apply_for_window(Window("vDiablo", "a"))
        d._apply_for_window(Window("vDiablo", "b"))
        assert publicados == ["Jogo"]

    def test_x11_nao_tem_quem_mostre(self):
        watcher = FocusWatcher()
        watcher._backend = focus._X11Focus()
        watcher.publish_profile("Jogo")  # não pode estourar
        watcher.publish_device("MX Master 4")
