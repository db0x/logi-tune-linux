# SPDX-License-Identifier: GPL-3.0-or-later
"""O mouse cai e volta: o receptor avisa, e o daemon reaplica o perfil.

Ao reconectar o mouse esquece o que mora nele e não na flash — DPI, inversão
da roda do polegar, botões desviados. Antes deste tratamento, uma noite de
sono do mouse levava o perfil embora; e desligá-lo derrubava o daemon, porque
o aviso de queda fazia perguntar ao mouse desligado pela tabela de features.

Os relatórios abaixo foram capturados de um receptor Bolt com o MX Master 4.
"""

from __future__ import annotations

from logitune.hidpp.device import HidppError
from logitune.hidpp.notifications import ConnectionEvent, NotificationListener

CAIU = bytes.fromhex("10024110" "4242b0")
VOLTOU = bytes.fromhex("10024110" "0242b0")


class _MouseDesligado:
    """Responde a tudo com erro, como um mouse que acabou de cair."""

    device_index = 2

    def __init__(self) -> None:
        self.perguntas = 0

    def feature_table(self):
        self.perguntas += 1
        raise HidppError(0x04)


class TestAvisoDoReceptor:
    def test_le_queda_e_volta(self):
        listener = NotificationListener(_MouseDesligado())
        assert listener.as_connection_event(listener._build(CAIU)) == ConnectionEvent(
            linked=False, wpid=0xB042, protocol=0x10
        )
        assert listener.as_connection_event(listener._build(VOLTOU)).linked is True

    def test_aviso_de_conexao_nao_pergunta_nada_ao_mouse(self):
        """Era isto que derrubava o daemon ao desligar o mouse."""
        mouse = _MouseDesligado()
        listener = NotificationListener(mouse)
        listener._build(CAIU)
        assert mouse.perguntas == 0

    def test_tabela_indisponivel_nao_estoura(self):
        listener = NotificationListener(_MouseDesligado())
        notificacao = listener._build(bytes.fromhex("11020f00" + "00" * 16))
        assert notificacao.feature_id is None

    def test_eh_aviso_de_dispositivo(self):
        listener = NotificationListener(_MouseDesligado())
        assert listener._is_notification(CAIU)
        outro_mouse = bytes([0x10, 0x03, *CAIU[2:]])
        assert not listener._is_notification(outro_mouse)


# -- no daemon ----------------------------------------------------------------


class _MouseSemRecursos:
    name = "Mouse falso"

    def __getattr__(self, _nome):
        return None


def _daemon():
    from logitune.config import Config
    from logitune.daemon.service import Daemon

    d = Daemon(Config(), _MouseSemRecursos())
    d.reaplicados = []
    d._apply_for_window = d.reaplicados.append
    return d


class TestDaemonReaplica:
    def test_volta_agenda_a_reaplicacao(self):
        d = _daemon()
        d._on_connection(ConnectionEvent(linked=True, wpid=0xB042, protocol=0x10))
        assert d._reapply_at is not None

    def test_queda_cancela_e_solta_teclas(self):
        """Um mouse desligado nunca diria para soltar: nem uma tecla segura por
        um botão, nem o Alt do alternador."""
        d = _daemon()
        soltos = []
        d._release_held = lambda: soltos.append("botão")
        d._switcher.cancel = lambda: soltos.append("alternador")
        d._on_connection(ConnectionEvent(linked=True, wpid=0xB042, protocol=0x10))
        d._on_connection(ConnectionEvent(linked=False, wpid=0xB042, protocol=0x10))
        assert d._reapply_at is None
        assert soltos == ["botão", "alternador"]

    def test_reaplicar_esquece_o_que_o_mouse_esqueceu(self):
        d = _daemon()
        d._diverted = [0x0052, 0x0053]
        d._wheel_diverted = True
        d.state.profile_name = "Jogo"
        d._reapply()
        assert d._diverted == []
        assert d._wheel_diverted is False
        assert d.state.profile_name == ""
        assert len(d.reaplicados) == 1
