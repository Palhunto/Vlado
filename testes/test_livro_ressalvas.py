"""Ressalvas do livro de registros (P66) que não eram barra: o parecer da Coruja sobre 28ef041 a 049f6e6 (R4, R7, R1, R2, N1 a N4)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES.parent / 'scripts'))
sys.path.insert(0, str(TESTES))

import livro_ativacao  # noqa: E402
import livro_registros as livro  # noqa: E402
import origens  # noqa: E402
import test_livro_origens  # noqa: E402
import test_livro_registros  # noqa: E402
import test_origens  # noqa: E402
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


class GravacaoVivaTest(test_livro_registros.Base):
    """N1: a gravação deste processo fica viva sob o mesmo ``_MEMO`` que pôs a intenção no livro: ninguém a encerra por fora logo depois da intenção."""

    def test_encerrar_logo_depois_da_intencao_e_recusado_e_a_gravacao_confirma(self):
        r, real, visto = _id(), livro.acrescentar_varias, {}
        destino = self.arquivo(r, 1)

        def logo_depois(root, caso, linhas, **opcoes):
            numeros = real(root, caso, linhas, **opcoes)
            if linhas[0][0] == 'intencao' and 'encerrar' not in visto:  # o instante entre a intenção no livro e o resto da gravação
                try:
                    visto['encerrar'] = livro.encerrar_pendencia(root, caso, numeros[0], destino, por='partida')
                except ValueError as erro:
                    visto['encerrar'] = str(erro)
            return numeros
        with mock.patch.object(livro, 'acrescentar_varias', logo_depois):
            self.gravar(r, 1, 'x')
        self.assertIn('em andamento', visto['encerrar'])
        self.assertEqual(livro._carregar(self.caminho())[0].abandonos, [])
        self.assertEqual(self.problemas(), [])
        self.assertEqual(livro.gravacoes_vivas(self.root, CASO), set())


class LoteQueFalhaTest(test_livro_registros.Base):
    """N4: o ``write`` de um lote que falha tira só a linha pela metade; as linhas completas, que outro processo pode já ter lido, ficam."""

    def test_quem_leu_a_linha_completa_de_um_lote_que_falhou_nao_ve_livro_reescrito(self):
        livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='1' * 64)
        caminho, real, retrato = self.caminho(), os.write, {}

        def falha_no_meio(descritor, dados):
            if 'lido' in retrato:
                raise OSError(28, 'disco cheio')
            primeira = bytes(dados).index(b'\n') + 1
            gravados = real(descritor, bytes(dados[:primeira + 20]))  # a primeira linha inteira e o começo da segunda
            retrato['lido'] = caminho.read_bytes()  # o que outro processo leria neste instante
            return gravados
        lote = [('intencao', {'c': 'falso', 'r': _id(), 's': 1, 'h': '2' * 64}), ('intencao', {'c': 'falso', 'r': _id(), 's': 1, 'h': '3' * 64})]
        with mock.patch.object(livro.os, 'write', falha_no_meio), self.assertRaises(OSError):
            livro.acrescentar_varias(self.root, CASO, lote)
        lido = retrato['lido']
        self.assertEqual(caminho.read_bytes(), lido[:lido.rindex(b'\n') + 1], 'a linha completa do lote fica; a pela metade sai')
        outro = livro._Cache()  # o outro processo: a cadeia dele vai até a linha completa do lote, que ele leu
        parou = outro.livro.consumir(lido, 0)
        outro.corrente.update(lido[:parou])
        outro.comprimento = parou
        with livro._MEMO:
            livro._CACHE[livro._chave(caminho)] = outro
        registro, reescrito = livro._carregar(caminho)
        self.assertFalse(reescrito)
        self.assertEqual(registro.proxima, 3)
        self.assertEqual(len(livro.pendencias(self.root, CASO)), 2)
        self.assertEqual(livro.acrescentar(self.root, CASO, 'intencao', c='falso', r=_id(), s=1, h='4' * 64), 3, 'e a cadeia continua')


class GravacaoPorCimaDaTrocaTest(test_livro_registros.Base):
    """R1: a gravação seguinte não apaga a acusação. ``gravacao`` recebe o hash do evento anterior como quem grava o leu e recusa se não é o que o
    livro viu."""

    def test_gravar_por_cima_de_um_evento_trocado_e_recusado_e_a_acusacao_fica(self):
        r = _id()
        self.gravar(r, 1, 'x').write_bytes(self.conteudo('trocado'))  # alguém troca o único evento por outro válido
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])
        linhas = len(self.linhas())
        with self.assertRaisesRegex(ValueError, 'o evento anterior não é o que o livro viu'):
            self.gravar(r, 2, 'y')  # quem atualiza leu o evento trocado: é esse o anterior que ele encadeia
        self.assertEqual(len(self.linhas()), linhas, 'nada foi para o livro')
        self.assertFalse(self.arquivo(r, 2).exists())
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')], 'a acusação fica')

    def test_o_anterior_que_o_livro_viu_grava_e_o_registro_novo_nao_tem_anterior(self):
        r = _id()
        self.gravar(r, 1, 'x')
        self.gravar(r, 2, 'y')
        self.assertEqual(self.problemas(), [])
        with self.assertRaisesRegex(ValueError, 'o evento anterior não é o que o livro viu'):
            with livro.gravacao(self.root, CASO, 'falso', _id(), 1, '1' * 64, self.root / 'x.json', anterior='2' * 64):
                pass
        self.assertEqual(livro.pendencias(self.root, CASO), [])


class AtualizarPorCimaDaTrocaTest(test_livro_origens.Base):
    """R1 pelo caminho do produto: a origem trocada à mão (fonte protegida por download) não volta a conferir quando a pessoa atualiza o registro."""

    def test_a_atualizacao_por_cima_da_troca_e_recusada_e_a_protecao_fica(self):
        r = self.registrar(**test_livro_origens.PROTEGIDA)
        self.trocar_o_ultimo(r['id'], tipo='download', url='https://tce.example/doc/1', baixado_em=test_origens.QUANDO)
        self.assertTrue(self.protecao()[1]['todos'], 'controle: o livro acusa a troca e a fonte protegida fecha')
        atual = origens.COLECAO.detalhe(self.root, CASO, r['id'])
        self.assertEqual(atual['estado']['tipo'], 'download', 'controle: a leitura do mecanismo aceita o evento trocado')
        linhas = len(self.linhas())
        with self.assertRaisesRegex(ValueError, 'não confere com o livro de registros'):
            self.corrigir(atual, tipo='download', url='https://tce.example/doc/2', baixado_em=test_origens.QUANDO)
        self.assertEqual(len(origens.COLECAO.detalhe(self.root, CASO, r['id'])['historico']), 1, 'nada foi salvo')
        self.assertEqual(len(self.linhas()), linhas, 'nada foi para o livro')
        protegidos, d = self.protecao()
        self.assertTrue(d['todos'], 'a acusação fica')
        self.assertLessEqual(self.todos, protegidos)


class ReconciliacaoAMaoTest(test_livro_registros.Base):
    """R2: a linha de reconciliação posta à mão legaliza o acréscimo, não a troca do que o livro tinha visto: o evento de antes dela segue conferido."""

    def reconciliar_a_mao(self, r, s, h):
        ponta = livro.ponta(self.root, CASO)
        linha = {'n': ponta['linhas'] + 1, 'tipo': 'reconciliacao', 'em': '2026-12-04T00:00:00', 'a': ponta['hash'], 'c': 'falso', 'r': r, 's': s,
                 'h': h, 'por': 'operador'}
        with open(self.caminho(), 'ab') as arquivo:
            arquivo.write(livro._serializar(linha) + b'\n')

    def test_trocar_o_evento_visto_e_reconciliar_um_novo_a_mao_continua_acusado(self):
        r = _id()
        self.gravar(r, 1, 'x').write_bytes(self.conteudo('trocado'))
        segundo = self.arquivo(r, 2)
        segundo.write_bytes(self.conteudo('acrescentado, encadeado ao trocado'))
        self.reconciliar_a_mao(r, 2, hashlib.sha256(segundo.read_bytes()).hexdigest())
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])
        self.gravar(r, 3, 'z')  # uma gravação depois da reconciliação (o anterior é o 2, que ela pôs no livro) não tira a âncora
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')])

    def test_a_reconciliacao_sem_troca_confere_e_guarda_a_ancora(self):
        r = _id()
        self.gravar(r, 1, 'x')
        segundo = self.arquivo(r, 2)
        segundo.write_bytes(self.conteudo('de uma versão antiga'))  # evento sem linha: o que a reconciliação do operador aceita
        self.assertEqual(self.problemas(), [('evento_sem_linha', 'adulteracao')])
        self.reconciliar_a_mao(r, 2, hashlib.sha256(segundo.read_bytes()).hexdigest())
        self.assertEqual(self.problemas(), [])
        registro = livro._carregar(self.caminho())[0].registros[('falso', r)]
        self.assertEqual(registro['ancoras'], [{'s': 1, 'h': hashlib.sha256(self.conteudo('x')).hexdigest()}])


class AdulteracaoQuePersisteTest(test_livro_registros.Base):
    """N2: a adulteração que já resistiu à segunda leitura sob a trava não pega a trava de novo enquanto o livro não muda."""

    def contar_travas(self):
        real, travas = livro._travado, []

        def contando(pasta):
            travas.append(pasta)
            return real(pasta)
        self.enterContext(mock.patch.object(livro, '_travado', contando))
        return travas

    def test_a_mesma_adulteracao_com_o_livro_parado_nao_pega_a_trava_de_novo(self):
        self.gravar(_id(), 1, 'x').write_bytes(self.conteudo('trocado'))
        travas, esperado = self.contar_travas(), [('evento_diferente', 'adulteracao')]
        self.assertEqual(self.problemas(), esperado)
        self.assertEqual(len(travas), 1, 'a primeira vez confere sob a trava')
        for _ in range(3):
            self.assertEqual(self.problemas(), esperado)
        self.assertEqual(len(travas), 1, 'as seguintes, com o livro parado, não pegam a trava')
        self.gravar(_id(), 1, 'outro')  # o livro mudou
        del travas[:]
        self.assertEqual(self.problemas(), esperado)
        self.assertEqual(self.problemas(), esperado)
        self.assertEqual(len(travas), 1, 'com o livro mudado, confere sob a trava uma vez')

    def test_a_adulteracao_nova_pega_a_trava_e_o_verificador_do_operador_sempre(self):
        self.gravar(_id(), 1, 'x').write_bytes(self.conteudo('trocado'))
        segundo = self.gravar(_id(), 1, 'y')
        travas = self.contar_travas()
        self.problemas()
        segundo.write_bytes(self.conteudo('também trocado'))  # outra adulteração, com o livro parado
        del travas[:]
        self.assertEqual(self.problemas(), [('evento_diferente', 'adulteracao')] * 2)
        self.assertEqual(len(travas), 1, 'o que não estava lembrado confere sob a trava')
        del travas[:]
        for _ in range(2):
            self.assertEqual(len(livro.verificar(self.root, CASO)['problemas']), 2)
        self.assertEqual(len(travas), 2, 'o verificador do operador (sem cache) confere sob a trava toda vez')


class FormatoDaColecaoTest(test_livro_registros.Base):
    """R7: as coleções do livro são as do produto, cada uma com a letra dos ids dela; ``revisao_humana`` não cabe no formato e sai da lista fixa."""

    def test_a_tabela_do_livro_e_a_das_declaracoes_do_produto(self):
        scripts, declaradas = TESTES.parent / 'scripts', {}
        for arquivo in sorted(scripts.glob('*.py')):
            for nome, prefixo in re.findall(r"\bColecao\(\s*'([a-z_]+)',\s*'([A-Z])'", arquivo.read_text(encoding='utf-8')):
                self.assertNotIn(nome, declaradas, f'{nome} declarada duas vezes')
                declaradas[nome] = prefixo
        for nome, modulo in (('lai', 'lai_registro.py'), ('diligencias', 'diligencias.py')):
            achado = re.search(r"^ID = r'([A-Z])\[a-f0-9\]\{32\}'$", (scripts / modulo).read_text(encoding='utf-8'), re.M)
            declaradas[nome] = achado.group(1)
        self.assertEqual(declaradas, livro.PREFIXOS)
        self.assertEqual(livro.COLECOES, frozenset(declaradas))
        self.assertNotIn('revisao_humana', livro.COLECOES)

    def test_o_id_fora_do_formato_da_colecao_e_recusado(self):
        for c, r in (('origens', 'F' + 'a' * 32), ('relacoes', 'P' + 'a' * 32), ('revisao_humana', 'r2'), ('revisao_humana', 'O' + 'a' * 32),
                     (['origens'], 'O' + 'a' * 32)):
            with self.subTest(c=c, r=r), self.assertRaisesRegex(ValueError, 'campos inválidos'):
                livro.acrescentar(self.root, CASO, 'intencao', c=c, r=r, s=1, h='1' * 64)
        for c, r in (('origens', 'O' + 'a' * 32), ('relacoes', 'L' + 'a' * 32), ('lai', 'L' + 'a' * 32), ('falso', _id())):
            livro.acrescentar(self.root, CASO, 'intencao', c=c, r=r, s=1, h='1' * 64)
        self.assertEqual([(l['c'], l['r'][0]) for l in self.linhas()], [('origens', 'O'), ('relacoes', 'L'), ('lai', 'L'), ('falso', 'F')])

    def test_o_formato_do_produto_e_fixo_e_um_mecanismo_novo_registra_o_seu(self):
        antes = dict(livro._MECANISMOS)
        with self.assertRaisesRegex(ValueError, 'formato'):
            livro.registrar_mecanismo('origens', lambda root, caso: {}, formato=re.compile(r'r[0-9]{1,6}'))
        self.assertEqual(livro._MECANISMOS, antes, 'nada muda')
        self.addCleanup(livro._MECANISMOS.pop, 'revisao_humana', None)
        self.addCleanup(livro._FORMATOS_REGISTRADOS.pop, 'revisao_humana', None)
        livro.registrar_mecanismo('revisao_humana', lambda root, caso: {}, formato=re.compile(r'r[0-9]{1,6}'))
        livro.acrescentar(self.root, CASO, 'intencao', c='revisao_humana', r='r2', s=1, h='1' * 64)
        with self.assertRaisesRegex(ValueError, 'campos inválidos'):
            livro.acrescentar(self.root, CASO, 'intencao', c='revisao_humana', r='nome de uma pessoa', s=1, h='2' * 64)


if __name__ == '__main__':
    unittest.main()
