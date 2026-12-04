"""Cenários de adulteração de histórico (P66, item F), compartilhados pelo teste completo (test_adulteracao_historico, suite_lenta) e
pela fumaça de três mecanismos (test_adulteracao_historico_fumaca, suíte rápida).

Contrato que o livro cumpre: ``livro_registros.conferir(root, caso)`` devolve a lista de problemas (vazia quando tudo confere) e a leitura
do próprio mecanismo pode, em vez disso, recusar por histórico divergente. «Perceber» = uma das duas coisas.

``AINDA_VERMELHOS``: os mecanismos que ainda não têm o livro; cada commit que cobre um mecanismo o tira daqui. Um teste marcado que passar vira
«sucesso inesperado» e a suíte avisa. ``VLADO_VER_VERMELHOS=1`` roda sem a marca, para ver a falha.
"""
import importlib
import json
import os
from pathlib import Path
import shutil
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apoio_historicos  # noqa: E402
import apoio_historicos_colecoes  # noqa: E402,F401  (registra os construtores)
import apoio_historicos_extra  # noqa: E402,F401  (sem try: se o arquivo faltar, nenhum teste pode rodar em silêncio com menos mecanismos)

MECANISMOS = frozenset({'origens', 'ocr', 'outro_lado', 'publicacoes', 'dossies', 'redacao', 'hipoteses', 'perguntas', 'linha_do_tempo', 'entidades', 'relacoes',
                        'sugestoes', 'tabelas', 'tarjas', 'lai', 'diligencias', 'revisao_humana'})  # os 17 do plano: nada fixa isto além deste conjunto

CONSTRUTORES = apoio_historicos.CONSTRUTORES
eventos_da = apoio_historicos.eventos_da

# Mecanismos ainda sem o livro (vermelhos hoje). O commit que liga cada um ao livro o retira desta lista: o 4 (P66) ligou «origens».
LIGADOS_AO_LIVRO = frozenset({'origens'})
AINDA_VERMELHOS = set() if os.environ.get('VLADO_VER_VERMELHOS') else set(CONSTRUTORES) - LIGADOS_AO_LIVRO  # VLADO_VER_VERMELHOS=1: sem a marca


def _livro():
    try:
        return importlib.import_module('livro_registros')
    except ModuleNotFoundError as erro:
        if erro.name != 'livro_registros':
            raise
        return None


def percebe(h):
    """A adulteração foi percebida: a leitura do mecanismo recusa por divergência, ou o livro aponta problema."""
    if h.ler() == 'divergente':
        return True
    livro = _livro()
    return bool(livro) and bool(livro.conferir(h.root, h.caso))


def formato_da_troca_e_o_do_produto(h):
    """``(o original está no formato do produto, a troca também)``: a troca só muda o conteúdo, não o jeito de gravar."""
    original = eventos_da(h.pasta)[-1].read_bytes()
    novo = h.trocar(original)
    grava = apoio_historicos.como_o_produto_grava
    return (original == grava(json.loads(original.decode('utf-8'))), novo == grava(json.loads(novo.decode('utf-8'))))


def _trocar(h, indice):
    arquivo = eventos_da(h.pasta)[indice]
    original = arquivo.read_bytes()
    novo = h.trocar(original)
    assert novo != original and json.loads(novo.decode('utf-8')).keys() == json.loads(original.decode('utf-8')).keys()
    arquivo.write_bytes(novo)


def _trocar_o_unico(h):
    _trocar(h, 0)


def _trocar_o_ultimo(h):
    _trocar(h, -1)


def _trocar_o_primeiro(h):
    _trocar(h, 0)


def _truncar(h):
    eventos_da(h.pasta)[-1].unlink()


def _apagar_a_pasta(h):
    shutil.rmtree(h.pasta)


def _json_quebrado(h):
    eventos_da(h.pasta)[-1].write_bytes(b'{"quebrado": ')


# nome do cenário -> (eventos do histórico, ação, vermelho hoje?). Os que já passam hoje (primeiro evento, JSON quebrado) guardam o que existe.
CENARIOS = {
    'troca_do_unico_evento_por_valor_valido': (1, _trocar_o_unico, True),
    'troca_do_ultimo_de_dois_eventos_por_valor_valido': (2, _trocar_o_ultimo, True),
    'truncar_retira_o_ultimo_evento': (2, _truncar, True),
    'pasta_do_registro_apagada_com_um_evento': (1, _apagar_a_pasta, True),
    'pasta_do_registro_apagada_com_dois_eventos': (2, _apagar_a_pasta, True),
    'troca_do_primeiro_de_dois_eventos_ja_e_percebida': (2, _trocar_o_primeiro, False),
    'json_quebrado_no_ultimo_ja_e_percebido': (2, _json_quebrado, False),
    'json_quebrado_no_unico_ja_e_percebido': (1, _json_quebrado, False),
}



def _montar(mecanismo, cenario):
    eventos, acao, vermelho = CENARIOS[cenario]

    def teste(self):
        h = CONSTRUTORES[mecanismo](eventos)
        if h is None:
            self.skipTest(f'{mecanismo} não admite {eventos} evento(s)')
        self.addCleanup(h.limpar)
        self.assertEqual(h.ler(), 'ok')
        acao(h)
        self.assertTrue(percebe(h), f'{mecanismo}: «{cenario}» passou sem ninguém perceber')
    teste.__name__ = f'test_{mecanismo}__{cenario}'
    if vermelho and mecanismo in AINDA_VERMELHOS:
        teste = unittest.expectedFailure(teste)
    return teste


def classe_de_testes(mecanismos, nome='AdulteracaoDeHistoricoTest'):
    """Um TestCase com um teste por mecanismo e por cenário."""
    atributos = {'__doc__': 'Um teste por mecanismo e por cenário (gerados).'}
    for mecanismo in sorted(mecanismos):
        for cenario in CENARIOS:
            teste = _montar(mecanismo, cenario)
            atributos[teste.__name__] = teste
    return type(nome, (unittest.TestCase,), atributos)
