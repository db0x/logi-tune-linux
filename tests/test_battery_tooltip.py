# SPDX-License-Identifier: GPL-3.0-or-later
"""A carga do mouse no tooltip do painel do GNOME.

O daemon lê a bateria ao começar, quando o mouse volta e depois a cada cinco
minutos — a carga muda devagar e cada leitura é uma ida e volta pelo rádio.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from logitune.daemon import service
from logitune.hidpp.device import NoResponse
from logitune.hidpp.notifications import ConnectionEvent


class _Painel:
    def __init__(self) -> None:
        self.cargas: list[tuple] = []

    def publish_battery(self, porcento, carregando) -> None:
        self.cargas.append((porcento, carregando))

    def publish_device(self, _nome) -> None:
        pass

    def current(self):
        return None


class _Bateria:
    def __init__(self, porcento=85, carregando=False, falha=False) -> None:
        self.porcento, self.carregando, self.falha = porcento, carregando, falha
        self.leituras = 0

    def get_status(self):
        self.leituras += 1
        if self.falha:
            raise NoResponse("sem resposta")
        return SimpleNamespace(percentage=self.porcento, is_charging=self.carregando)


class _Mouse:
    name = "MX Master 4"

    def __init__(self, bateria) -> None:
        self.battery = bateria

    def __getattr__(self, _nome):
        return None


def _daemon(bateria):
    from logitune.config import Config

    d = service.Daemon(Config(), _Mouse(bateria))
    d.focus = _Painel()
    d._apply_for_window = lambda _janela: None
    return d


class TestLeitura:
    def test_le_e_manda_para_o_painel(self):
        d = _daemon(_Bateria(porcento=85, carregando=True))
        d._publish_battery()
        assert d.focus.cargas == [(85, True)]

    def test_agenda_a_proxima_leitura(self, monkeypatch):
        monkeypatch.setattr(service.time, "monotonic", lambda: 1000.0)
        d = _daemon(_Bateria())
        d._publish_battery()
        assert d._battery_at == 1000.0 + service._BATTERY_POLL

    def test_sem_porcentagem_vai_como_none(self):
        d = _daemon(_Bateria(porcento=None))
        d._publish_battery()
        assert d.focus.cargas == [(None, False)]

    def test_falha_na_leitura_nao_manda_nada_e_tenta_depois(self):
        d = _daemon(_Bateria(falha=True))
        d._publish_battery()
        assert d.focus.cargas == []
        assert d._battery_at is not None

    def test_mouse_sem_bateria_para_de_tentar(self):
        d = _daemon(None)
        d._publish_battery()
        assert d.focus.cargas == []
        assert d._battery_at is None


class TestComAConexao:
    def test_mouse_desconectado_nao_e_lido(self):
        d = _daemon(_Bateria())
        d._on_connection(ConnectionEvent(linked=False, wpid=0xB042, protocol=0x10))
        assert d._battery_at is None

    def test_mouse_que_volta_e_lido_logo(self):
        d = _daemon(_Bateria())
        d._battery_at = None
        d._reapply()
        assert d._battery_at == 0.0


class TestParaAExtensao:
    @pytest.fixture
    def shell(self):
        from logitune.daemon.focus import ShellFocus

        s = ShellFocus()
        s.enviados = []
        s._call_extension = lambda metodo, assin, valores: s.enviados.append(
            (metodo, assin, valores)
        )
        s._schedule = lambda envio: envio()
        return s

    def test_antes_da_primeira_leitura_nao_manda(self, shell):
        shell._send_battery()
        assert shell.enviados == []

    def test_manda_porcento_e_carregando(self, shell):
        shell.publish_battery(42, True)
        assert shell.enviados == [("SetBattery", "(ib)", (42, True))]

    def test_sem_porcento_vai_menos_um(self, shell):
        shell.publish_battery(None, False)
        assert shell.enviados == [("SetBattery", "(ib)", (-1, False))]
