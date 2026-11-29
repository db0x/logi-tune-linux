# SPDX-License-Identifier: GPL-3.0-or-later
"""Configuração comum da suíte.

Os testes comparam mensagens com o texto em inglês do código. Sem fixar o
idioma, o resultado dependia da sessão de quem roda: numa máquina em alemão ou
português, com os catálogos compilados, ``_("installation")`` deixava de ser
``"installation"`` e o teste do doctor falhava sem que nada estivesse errado.

O idioma é fixado aqui no topo, ao carregar este arquivo, e não só numa
fixture: o pytest carrega o conftest antes dos módulos de teste, e alguns
módulos do programa traduzem ao serem importados (os rótulos dos botões em
``CONTROL_LABELS``). Uma fixture chegaria tarde para eles.
"""

from __future__ import annotations

import os

import pytest

from logitune import i18n

_IDIOMA_DA_SESSAO = os.environ.get("LOGITUNE_LANG")
os.environ["LOGITUNE_LANG"] = "en"
i18n.reload_language()


@pytest.fixture(autouse=True, scope="session")
def _idioma_do_codigo():
    """Roda a suíte no inglês do código e devolve o idioma ao terminar.

    ``en`` não tem catálogo, então o gettext cai no texto original — o mesmo
    caminho de uma instalação sem tradução.
    """
    yield
    if _IDIOMA_DA_SESSAO is None:
        os.environ.pop("LOGITUNE_LANG", None)
    else:
        os.environ["LOGITUNE_LANG"] = _IDIOMA_DA_SESSAO
    i18n.reload_language()
