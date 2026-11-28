# SPDX-License-Identifier: GPL-3.0-or-later
"""Configuração comum da suíte.

Os testes comparam mensagens com o texto em inglês do código. Sem fixar o
idioma, o resultado dependia da sessão de quem roda: numa máquina em alemão ou
português, com os catálogos compilados, ``_("installation")`` deixava de ser
``"installation"`` e o teste do doctor falhava sem que nada estivesse errado.
"""

from __future__ import annotations

import pytest

from logitune import i18n


@pytest.fixture(autouse=True, scope="session")
def _idioma_do_codigo():
    """Roda a suíte no inglês do código, seja qual for o idioma da sessão.

    ``en`` não tem catálogo, então o gettext cai no texto original — o mesmo
    caminho de uma instalação sem tradução.
    """
    mp = pytest.MonkeyPatch()
    mp.setenv("LOGITUNE_LANG", "en")
    i18n.reload_language()
    yield
    mp.undo()
    i18n.reload_language()
