"""P66 (item F): adulteração de um histórico de eventos encadeados, em todos os mecanismos que o usam.

Hoje o evento N guarda o hash dos bytes do N-1, então o último (ou o único) evento de um histórico não é guardado por ninguém:
trocar por um valor VÁLIDO, truncar e apagar a pasta do registro passam sem aviso. O livro de registros do caso (plano
.maestro/equipe/PLANO_LIVRO_DE_REGISTROS.md) fecha isso; estes testes fixam o que se promete.

Contrato que o livro cumpre: ``livro_registros.conferir(root, caso)`` devolve a lista de problemas (vazia quando tudo confere) e a leitura
do próprio mecanismo pode, em vez disso, recusar por histórico divergente. «Perceber» = uma das duas coisas.

``AINDA_VERMELHOS``: os mecanismos que ainda não têm o livro; cada commit que cobre um mecanismo o tira daqui (o teste passa a valer sem
``expectedFailure``). Um teste marcado que passar vira «sucesso inesperado» e a suíte avisa.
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
try:
    import apoio_historicos_extra  # noqa: E402,F401
except ModuleNotFoundError as erro:
    if erro.name != 'apoio_historicos_extra':
        raise

CONSTRUTORES = apoio_historicos.CONSTRUTORES
eventos_da = apoio_historicos.eventos_da

# Mecanismos ainda sem o livro (vermelhos hoje). O commit que liga cada um ao livro o retira desta lista.
AINDA_VERMELHOS = set() if os.environ.get('VLADO_VER_VERMELHOS') else set(CONSTRUTORES)  # VLADO_VER_VERMELHOS=1: roda sem a marca, para ver a falha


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


class IntegridadeTest(unittest.TestCase):
    """Controle: histórico intacto não é percebido como adulterado (vale hoje e com o livro)."""

    def test_o_historico_intacto_le_ok_e_nao_tem_problema(self):
        for nome, construir in CONSTRUTORES.items():
            for eventos in (1, 2):
                h = construir(eventos)
                if h is None:
                    continue
                with self.subTest(mecanismo=nome, eventos=eventos):
                    self.addCleanup(h.limpar)
                    self.assertEqual(h.ler(), 'ok')
                    livro = _livro()
                    self.assertEqual(livro.conferir(h.root, h.caso) if livro else [], [])
                    self.assertEqual(len(eventos_da(h.pasta)), eventos)

    def test_a_troca_de_apoio_e_valida_para_o_formato_e_a_leitura_a_aceita_hoje(self):
        """A «troca válida» do apoio mantém o JSON e as chaves: o que uma mão externa escreveria sem quebrar nada."""
        for nome, construir in CONSTRUTORES.items():
            h = construir(1)
            with self.subTest(mecanismo=nome):
                self.addCleanup(h.limpar)
                _trocar_o_unico(h)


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


class AdulteracaoDeHistoricoTest(unittest.TestCase):
    """Um teste por mecanismo e por cenário (gerados abaixo)."""


for _mecanismo in sorted(CONSTRUTORES):
    for _cenario in CENARIOS:
        _teste = _montar(_mecanismo, _cenario)
        setattr(AdulteracaoDeHistoricoTest, _teste.__name__, _teste)


if __name__ == '__main__':
    unittest.main()
