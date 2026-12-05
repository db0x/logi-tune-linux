# SPDX-License-Identifier: GPL-3.0-or-later
"""Sem mouse o serviço espera, e o painel do GNOME diz que falta o mouse.

Antes o daemon saía sem mouse; o systemd o reiniciava a cada cinco segundos,
o journal enchia, e o painel mostrava "serviço parado" num notebook usado só
com o touchpad — quando o serviço estava bem e o que faltava era o mouse.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from logitune.daemon import service
from logitune.hidpp.notifications import ConnectionEvent


class _Painel:
    """Faz o papel do FocusWatcher, guardando o que o painel recebeu."""

    def __init__(self) -> None:
        self.mouses: list[str] = []
        self.perfis: list[str] = []
        self.fechado = False

    def open(self) -> bool:
        return True

    def close(self) -> None:
        self.fechado = True

    def publish_device(self, nome: str) -> None:
        self.mouses.append(nome)

    def publish_profile(self, nome: str) -> None:
        self.perfis.append(nome)

    def publish_changes(self, _linhas) -> None:
        pass

    def current(self):
        return None


@pytest.fixture
def painel(monkeypatch):
    p = _Painel()
    monkeypatch.setattr(service, "FocusWatcher", lambda: p)
    # Os sinais seriam do processo de teste inteiro.
    monkeypatch.setattr(service.signal, "signal", lambda *_a: None)
    return p


class TestEsperaPeloMouse:
    def test_mouse_ja_conectado_nao_espera(self, painel, monkeypatch):
        monkeypatch.setattr(service, "_discover", lambda: ["mouse"])
        assert service.wait_for_device(poll=0.001) == ["mouse"]
        assert painel.mouses == [], "com mouse não há o que avisar"

    def test_sem_mouse_avisa_e_espera_ele_aparecer(self, painel, monkeypatch):
        mouse = SimpleNamespace(name="MX Master 4")
        procuras = iter([[], [], [mouse]])
        monkeypatch.setattr(service, "_discover", lambda: next(procuras))
        assert service.wait_for_device(poll=0.001) == [mouse]
        assert painel.mouses == [""]
        assert painel.perfis == [""]
        assert painel.fechado

    def test_sinal_para_a_espera(self, painel, monkeypatch):
        tratadores = {}
        monkeypatch.setattr(
            service.signal, "signal", lambda sinal, f: tratadores.__setitem__(sinal, f)
        )
        chamadas = []

        def procurar():
            chamadas.append(1)
            if len(chamadas) == 2:
                tratadores[service.signal.SIGTERM]()
            return []

        monkeypatch.setattr(service, "_discover", procurar)
        assert service.wait_for_device(poll=0.001) is None
        assert painel.fechado

    def test_erro_na_procura_conta_como_sem_mouse(self, monkeypatch):
        def explode():
            raise OSError("hidraw sumiu")

        monkeypatch.setattr(service, "discover_devices", explode)
        assert service._discover() == []


# -- mouse que cai e volta com o daemon rodando -------------------------------


class _MouseSemRecursos:
    name = "MX Master 4"

    def __getattr__(self, _nome):
        return None


@pytest.fixture
def daemon():
    from logitune.config import Config

    d = service.Daemon(Config(), _MouseSemRecursos())
    d.focus = _Painel()
    d._apply_for_window = lambda _janela: None
    return d


class TestMouseQueCai:
    def test_queda_avisa_o_painel(self, daemon):
        daemon._on_connection(ConnectionEvent(linked=False, wpid=0xB042, protocol=0x10))
        assert daemon.focus.mouses == [""]

    def test_volta_devolve_o_nome(self, daemon):
        daemon._reapply()
        assert daemon.focus.mouses == ["MX Master 4"]


class TestMouseQueAcabouDeAparecer:
    """Achado durante a espera, o mouse ainda se arruma e esquece os desvios."""

    def _rodar_um_ciclo(self, monkeypatch, *, just_appeared):
        import os

        from logitune.config import Config

        leitura, escrita = os.pipe()
        mouse = _MouseSemRecursos()
        mouse.transport = SimpleNamespace(fileno=leitura)
        try:
            d = service.Daemon(Config(), mouse, just_appeared=just_appeared)
            painel = _Painel()
            painel.open = lambda: False
            painel.fileno = None
            d.focus = painel
            d._apply_for_window = lambda _janela: None
            monkeypatch.setattr(service.signal, "signal", lambda *_a: None)
            agendado = []
            # Para o laço na primeira volta, guardando o que ficou agendado.
            d._dispatch_gestures = lambda _r: (agendado.append(d._reapply_at), d.stop())
            d.run()
            return agendado[0]
        finally:
            os.close(leitura)
            os.close(escrita)

    def test_reaplica_o_perfil_depois_de_assentar(self, monkeypatch):
        assert self._rodar_um_ciclo(monkeypatch, just_appeared=True) is not None

    def test_mouse_que_ja_estava_la_nao_reaplica(self, monkeypatch):
        assert self._rodar_um_ciclo(monkeypatch, just_appeared=False) is None


# -- o que vai para a extensão ------------------------------------------------


class TestNomeParaAExtensao:
    def _shell(self):
        from logitune.daemon.focus import ShellFocus

        s = ShellFocus()
        enviados = []
        s._call_extension = lambda metodo, _assin, valores: enviados.append((metodo, valores))
        return s, enviados

    def test_antes_de_saber_nada_nao_manda(self):
        s, enviados = self._shell()
        s._send_device()
        assert enviados == []

    def test_sem_mouse_manda_vazio(self):
        s, enviados = self._shell()
        s._device_name = ""
        s._send_device()
        assert enviados == [("SetDevice", ("",))]

    def test_com_mouse_manda_o_nome(self):
        s, enviados = self._shell()
        s._device_name = "MX Master 4"
        s._send_device()
        assert enviados == [("SetDevice", ("MX Master 4",))]


# -- receptor desplugado com o daemon rodando ---------------------------------


class TestDispositivoQueSome:
    """O nó hidraw some: ler dá erro. O daemon tem de voltar a esperar."""

    def test_volta_para_a_espera_em_vez_de_cair(self, monkeypatch):
        import os

        from logitune.config import Config
        from logitune.hidpp.transport import TransportError

        leitura, escrita = os.pipe()
        os.write(escrita, b"x")  # o select vê o descritor como pronto
        mouse = _MouseSemRecursos()
        mouse.transport = SimpleNamespace(fileno=leitura)
        try:
            d = service.Daemon(Config(), mouse)
            painel = _Painel()
            painel.open = lambda: False
            painel.fileno = None
            d.focus = painel
            d._apply_for_window = lambda _janela: None
            monkeypatch.setattr(service.signal, "signal", lambda *_a: None)

            def desplugado():
                raise TransportError(19, "No such device")

            d._handle_device_event = desplugado

            assert d.run() == 1
            assert d._running, "não foi parado por sinal: main() deve voltar a esperar"
            assert painel.fechado
        finally:
            os.close(leitura)
            os.close(escrita)
