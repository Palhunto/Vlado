"""Ressalvas do livro de registros (P66) que não eram barra: o parecer da Coruja sobre 28ef041 a 049f6e6 (R4, R7, R1, R2, N1 a N4)."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))

import livro_ativacao  # noqa: E402
import livro_registros as livro  # noqa: E402
import test_livro_registros  # noqa: E402
from test_livro_registros import CASO, _id  # noqa: E402


class EscritaAteOFimTest(unittest.TestCase):
    """R4: a ficha, os ajustes e a pendência (``livro_ativacao._escrever``) são gravados até o fim antes de irem para o lugar."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pasta = Path(self.tmp.name)
        self.destino, self.temporario = self.pasta / 'ficha.json', self.pasta / '.ficha.tmp'
        self.valor = {'formato': 1, 'ativado_em': '2026-12-04T00:00:00', 'por': 'caso_criado', 'ativacao': {'n': 1, 'hash': 'a' * 64}}

    def test_o_write_curto_e_repetido_ate_o_fim(self):
        real, chamadas = os.write, []

        def curto(descritor, dados):
            chamadas.append(len(dados))
            return real(descritor, bytes(dados[:5]))
        with mock.patch.object(livro_ativacao.os, 'write', curto):
            livro_ativacao._escrever(self.destino, self.temporario, self.valor)
        self.assertEqual(self.destino.read_bytes(), livro_ativacao._bytes(self.valor))
        self.assertGreater(len(chamadas), 10, 'controle: o sistema gravou aos pedaços')
        self.assertFalse(self.temporario.exists())

    def test_o_write_que_nao_avanca_lanca_e_o_destino_fica_como_estava(self):
        antes = livro_ativacao._bytes({'formato': 1, 'antes': True})
        self.destino.write_bytes(antes)
        with mock.patch.object(livro_ativacao.os, 'write', return_value=0), self.assertRaises(OSError):
            livro_ativacao._escrever(self.destino, self.temporario, self.valor)
        self.assertEqual(self.destino.read_bytes(), antes)
        novo = self.pasta / 'ajustes.json'
        with mock.patch.object(livro_ativacao.os, 'write', return_value=0), self.assertRaises(OSError):
            livro_ativacao._escrever(novo, self.pasta / '.ajustes.tmp', self.valor)
        self.assertFalse(novo.exists(), 'nada pela metade no lugar')


class DeVerdadeiroTest(test_livro_registros.Base):
    """N3: ``de: true`` não vale como a intenção 1, nem gravado nem lido do arquivo."""

    def test_confirmacao_com_de_que_nao_e_inteiro_e_recusada_na_gravacao(self):
        self.assertEqual(livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64), 1)
        for valor in (True, 1.0, '1'):
            with self.subTest(valor=valor), self.assertRaisesRegex(ValueError, 'não há intenção aberta'):
                livro.acrescentar(self.root, CASO, 'confirmacao', de=valor)
        self.assertEqual([p['n'] for p in livro.pendencias(self.root, CASO)], [1])

    def test_a_linha_com_de_verdadeiro_no_arquivo_quebra_o_livro(self):
        livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)
        ponta = livro.ponta(self.root, CASO)
        linha = {'n': ponta['linhas'] + 1, 'tipo': 'confirmacao', 'em': '2026-12-04T00:00:00', 'a': ponta['hash'], 'de': True}
        with open(self.caminho(), 'ab') as arquivo:
            arquivo.write(livro._serializar(linha) + b'\n')
        lido, _ = livro._carregar(self.caminho(), usar_cache=False)
        self.assertEqual(lido.quebrado, {'linha': 2, 'detalhe': 'não há intenção aberta com esse número'})
        self.assertEqual(sorted(lido.abertas), [1])


if __name__ == '__main__':
    unittest.main()
