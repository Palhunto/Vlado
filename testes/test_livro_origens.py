"""O livro de registros ligado às origens e à fonte protegida (P66, commit 4).

A apuração é a do test_origens (``Ambiente.copia_completa``), com o livro ativado como o produto faz ao criar a apuração (``ativar_caso`` com
``por='caso_criado'``). A gravação de uma origem vai ao livro; a fonte protegida põe todos os documentos em proteção quando o livro acusa um
registro de origem (trocado por outro válido, retirado, sumido, gravação que não terminou) ou quando o estado do livro fecha. Só dados sintéticos.
"""
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import unittest
from unittest import mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caderno  # noqa: E402
import comum  # noqa: E402
import evidencias  # noqa: E402
import fonte_protegida  # noqa: E402
import livro_ativacao  # noqa: E402
import livro_registros as livro  # noqa: E402
import origens  # noqa: E402
import test_origens  # noqa: E402
import verificar_livro  # noqa: E402
from apoio_historicos import como_o_produto_grava, eventos_da  # noqa: E402

CASO = 'alpha'
PROTEGIDA = {'tipo': 'fonte_protegida', 'url': None, 'baixado_em': None}
REMETENTE = {'tipo': 'remetente_institucional', 'remetente': 'Secretaria Sintética'}


class _Queda(BaseException):
    """O processo morre no meio da gravação: nada do que viria depois roda, nem o tratamento de erro."""


class Base(test_origens.Base):
    ativar = True

    def setUp(self):
        super().setUp()
        livro.esquecer_cache()
        self.addCleanup(livro.esquecer_cache)
        if self.ativar:  # o gancho da criação (cadastrar_documentos.publicar) já ativou a apuração do ambiente de teste
            self.assertEqual(livro_ativacao.estado_do_caso(self.root, CASO)['estado'], 'ativo')
        else:
            self.desativar()
        self.todos = frozenset(d['documento_id'] for d in caderno.documentos(self.root, CASO)['documentos'])

    def desativar(self):
        """A apuração de antes desta versão: sem ficha e sem livro (a do ambiente de teste nasce ativa, pelo gancho da criação)."""
        livro_ativacao._caminho_da_ficha(self.root, CASO).unlink()
        shutil.rmtree(self.root / 'casos' / CASO / livro.PASTA)
        livro.esquecer_cache()
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, CASO)['estado'], 'inativo')

    def pasta(self, identificador):
        return origens.COLECAO.pasta(self.root, CASO) / identificador

    def linhas(self):
        caminho = self.root / 'casos' / CASO / livro.PASTA / livro.NOME
        return [json.loads(l) for l in caminho.read_bytes().split(b'\n') if l] if caminho.exists() else []

    def protecao(self):
        return fonte_protegida.protegidos(self.root, CASO), fonte_protegida.divergencias(self.root, CASO)

    def trocar_o_ultimo(self, identificador, **estado):
        """Troca o último evento por outro **válido**, no formato do produto: a leitura do mecanismo o aceita."""
        arquivo = eventos_da(self.pasta(identificador))[-1]
        dados = json.loads(arquivo.read_bytes().decode('utf-8'))
        dados['estado'].update(estado)
        arquivo.write_bytes(como_o_produto_grava(dados))

    def corrigir(self, registro, **mudancas):
        return origens.registrar(self.root, {'caso': CASO, 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': registro['id'],
                                             'anterior_sha256': registro['sha256'], **mudancas}, test_origens.CONTA)

    def queda_depois_da_troca(self, corpo):
        """A gravação morre entre a troca de nome do evento e a confirmação: o evento está no lugar, a intenção aberta."""
        acrescentar = livro.acrescentar

        def morre_na_confirmacao(root, caso, tipo, **campos):
            if tipo == 'confirmacao':
                raise _Queda()
            return acrescentar(root, caso, tipo, **campos)
        with mock.patch.object(livro, 'acrescentar', morre_na_confirmacao), self.assertRaises(_Queda):
            origens.registrar(self.root, corpo, test_origens.CONTA)


class GravacaoNoLivroTest(Base):
    def test_a_ordem_e_evento_com_fsync_intencao_troca_de_nome_fsync_da_pasta_e_confirmacao(self):
        """R4 da Coruja no 9d9424e: o evento e a pasta dele no disco antes da confirmação (uma queda de energia não deixa confirmação sem evento),
        e a intenção antes da troca de nome."""
        ordem = []
        acrescentar, renomear, fsync_do_arquivo = livro.acrescentar_varias, Path.rename, comum._fsync_arquivo

        def no_livro(root, caso, linhas, **opcoes):  # por onde passa toda linha (a intenção da gravação vai direto, viva: N1 da Coruja)
            ordem.extend(tipo for tipo, _ in linhas)
            return acrescentar(root, caso, linhas, **opcoes)

        def troca(caminho, destino):
            ordem.append('troca')
            return renomear(caminho, destino)

        def fsync_do_evento(descritor):
            ordem.append('fsync do evento')
            return fsync_do_arquivo(descritor)
        with mock.patch.object(livro, 'acrescentar_varias', no_livro), mock.patch.object(Path, 'rename', troca), \
                mock.patch.object(comum, '_fsync_arquivo', fsync_do_evento), \
                mock.patch.object(evidencias, '_fsync_pasta', lambda pasta: ordem.append(f'fsync da pasta {Path(pasta).name}')):
            criado = self.registrar()
            self.assertEqual(ordem, ['fsync do evento', 'intencao', 'troca', 'troca', f'fsync da pasta {criado["id"]}', 'fsync da pasta origens',
                                     'confirmacao'])
            del ordem[:]
            self.corrigir(criado, tipo='download', url='https://tce.example/doc/2', baixado_em=test_origens.QUANDO)
            self.assertEqual(ordem, ['fsync do evento', 'intencao', 'troca', f'fsync da pasta {criado["id"]}', 'confirmacao'])

    def test_a_intencao_leva_o_hash_do_evento_e_nenhum_nome(self):
        r = self.registrar(**REMETENTE, url=None, baixado_em=None)
        intencao, confirmacao = self.linhas()[-2:]
        self.assertEqual((intencao['tipo'], intencao['c'], intencao['r'], intencao['s']), ('intencao', 'origens', r['id'], 1))
        self.assertEqual(intencao['h'], livro._sha_do_arquivo(eventos_da(self.pasta(r['id']))[-1]))
        self.assertEqual((confirmacao['tipo'], confirmacao['de']), ('confirmacao', intencao['n']))
        bruto = (self.root / 'casos' / CASO / livro.PASTA / livro.NOME).read_bytes()
        for nome in ('Rita', 'Secretaria', self.doc['documento_id']):
            self.assertNotIn(nome.encode('utf-8'), bruto)
        self.assertEqual(livro.conferir(self.root, CASO), [])

    def test_com_o_livro_inativo_a_gravacao_nao_vai_ao_livro(self):
        (self.root / 'casos' / CASO / livro.PASTA / livro.NOME).unlink()
        livro_ativacao._caminho_da_ficha(self.root, CASO).unlink()
        livro.esquecer_cache()
        self.registrar()
        self.assertEqual(self.linhas(), [])


class ProtecaoPeloLivroTest(Base):
    def test_sem_problema_no_livro_a_protecao_e_a_de_antes(self):
        self.registrar(**PROTEGIDA)
        protegidos, d = self.protecao()
        self.assertEqual((protegidos, d['todos'], d['registros']), (frozenset({self.doc['documento_id']}), False, []))

    def test_trocar_o_unico_evento_de_fonte_protegida_por_um_remetente_institucional_valido_nao_tira_a_protecao(self):
        r = self.registrar(**PROTEGIDA)
        documento = self.doc['documento_id']
        self.trocar_o_ultimo(r['id'], **REMETENTE)
        self.assertEqual(origens.detalhe(self.root, CASO, r['id'])['tipo'], 'remetente_institucional')  # a troca é válida: a leitura a aceita
        protegidos, d = self.protecao()
        self.assertTrue(d['todos'])
        self.assertLessEqual(self.todos, protegidos)
        self.assertEqual(d['registros'], [{'id': r['id'], 'erro': fonte_protegida._ERRO_DO_LIVRO['evento_diferente'], 'documento_id': documento}])

    def test_retirar_o_evento_que_marcou_a_fonte_protegida_ou_apagar_o_registro_nao_tira_a_protecao(self):
        r = self.corrigir(self.registrar(), tipo='fonte_protegida')
        eventos_da(self.pasta(r['id']))[-1].unlink()
        self.assertEqual(origens.detalhe(self.root, CASO, r['id'])['tipo'], 'download')  # o que sobrou se lê
        protegidos, d = self.protecao()
        self.assertLessEqual(self.todos, protegidos)
        self.assertEqual([x['erro'] for x in d['registros']], [fonte_protegida._ERRO_DO_LIVRO['evento_retirado']])
        shutil.rmtree(self.pasta(r['id']))
        protegidos, d = self.protecao()
        self.assertLessEqual(self.todos, protegidos)
        self.assertEqual(d['registros'], [{'id': r['id'], 'erro': fonte_protegida._ERRO_DO_LIVRO['registro_ausente'], 'documento_id': None}])

    def test_o_registro_divergente_nao_entra_duas_vezes(self):
        r = self.registrar(**PROTEGIDA)
        eventos_da(self.pasta(r['id']))[-1].write_bytes(b'{"quebrado": ')
        _, d = self.protecao()
        self.assertEqual([x['id'] for x in d['registros']], [r['id']])

    def test_o_livro_apagado_com_a_ficha_no_lugar_protege_todos(self):
        self.registrar(**PROTEGIDA)
        (self.root / 'casos' / CASO / livro.PASTA / livro.NOME).unlink()
        protegidos, d = self.protecao()
        self.assertTrue(d['todos'])
        self.assertLessEqual(self.todos, protegidos)
        self.assertEqual([(x['id'], x['documento_id']) for x in d['registros']], [(None, None)])
        self.assertIn('livro_ausente', d['registros'][0]['erro'])

    def test_a_conferencia_que_falha_protege_todos(self):
        with mock.patch.object(livro_ativacao, '_visto', side_effect=RuntimeError('disco')), self.assertLogs('vlado.livro', 'ERROR'):
            protegidos, d = self.protecao()
        self.assertTrue(d['todos'])
        self.assertLessEqual(self.todos, protegidos)

    def test_a_gravacao_em_curso_neste_processo_nao_fecha_a_protecao(self):
        vistos = []

        def no_meio_da_gravacao(pasta):
            if not vistos:
                vistos.append(([p['problema'] for p in livro.conferir(self.root, CASO)], fonte_protegida.divergencias(self.root, CASO)['todos']))
        with mock.patch.object(evidencias, '_fsync_pasta', no_meio_da_gravacao):
            self.registrar(**PROTEGIDA)
        self.assertEqual(vistos, [(['pendente'], False)])  # o livro vê a intenção aberta; a fonte protegida sabe que é desta gravação


class PendenciaPorPessoaTest(Base):
    def test_a_queda_antes_da_troca_protege_todos_ate_a_mesma_tentativa_refeita(self):
        corpo = self.corpo(**PROTEGIDA)
        n = livro.acrescentar(self.root, CASO, 'intencao', c='origens', r='O' + corpo['requisicao_id'], s=1, h='0' * 64)  # a intenção ficou, o evento não
        self.assertTrue(fonte_protegida.divergencias(self.root, CASO)['todos'])
        self.assertEqual(livro_ativacao.resolver_pendencias_da_subida(self.root, CASO)['pendentes'], 1)  # em origens a partida não a encerra
        self.assertTrue(fonte_protegida.divergencias(self.root, CASO)['todos'])
        origens.registrar(self.root, corpo, test_origens.CONTA)  # a pessoa refaz, com a mesma tentativa da tela
        abandono = next(l for l in self.linhas() if l['tipo'] == 'abandono')
        self.assertEqual((abandono['de'], abandono['por']), (n, 'pessoa'))
        self.assertEqual(livro.pendencias(self.root, CASO), [])
        protegidos, d = self.protecao()
        self.assertEqual((d['todos'], protegidos), (False, frozenset({self.doc['documento_id']})))

    def test_o_aviso_da_pendencia_sem_registro_diz_o_que_a_encerra_de_fato(self):
        """R1 da Coruja no 6bcf92df: a queda no primeiro evento deixa a pendência sem registro no disco. O aviso não manda salvar um registro que não
        existe: diz que só a mesma tentativa a encerra e, fora dela, o comando de quem administra a instalação, com a apuração e o registro."""
        corpo = self.corpo(**PROTEGIDA)
        identificador = 'O' + corpo['requisicao_id']
        livro.acrescentar(self.root, CASO, 'intencao', c='origens', r=identificador, s=1, h='0' * 64)
        [registro] = fonte_protegida.divergencias(self.root, CASO)['registros']
        self.assertEqual(registro['id'], identificador)
        self.assertEqual(registro['erro'], fonte_protegida._PENDENTE_SEM_REGISTRO.format(caso=CASO, registro=identificador))
        self.assertNotIn('salvar esse mesmo registro', registro['erro'])
        # Os dois casos (barra da Coruja no cfc8ca73): a mesma tela só encerra numa Mesa com contas; sem contas, o caminho é o comando do administrador.
        self.assertIn('Numa Mesa com contas, repetir o envio na mesma tela, sem recarregar a página, encerra a pendência', registro['erro'])
        self.assertIn('Numa Mesa sem contas, e em qualquer outro caso, quem administra a instalação encerra a pendência com a Mesa parada: python',
                      registro['erro'])
        self.assertNotRegex(registro['erro'], r'(?<!contas, )[Rr]epetir o envio na mesma tela', 'a mesma tela nunca aparece sem a condição das contas')
        self.assertTrue(registro['erro'].endswith(
            f'python scripts/ativar_livro.py --servidor-parado --encerrar-pendencia {CASO} {identificador} --razao queda_na_gravacao'))
        import contextlib, io
        import ativar_livro  # o comando do aviso existe e encerra a pendência, como o aviso diz
        with contextlib.redirect_stdout(io.StringIO()) as saida:
            self.assertEqual(ativar_livro.main(['--raiz', str(self.root), '--servidor-parado', '--encerrar-pendencia', CASO, identificador,
                                                '--razao', 'queda_na_gravacao']), 0)
        self.assertEqual(saida.getvalue().strip(), '"abandonada"')
        self.assertEqual(livro.pendencias(self.root, CASO), [])

    def test_com_o_registro_no_disco_o_aviso_da_pendencia_segue_mandando_salvar_o_mesmo_registro(self):
        corpo = self.corpo(**PROTEGIDA)
        self.queda_depois_da_troca(corpo)
        [registro] = fonte_protegida.divergencias(self.root, CASO)['registros']
        self.assertEqual(registro['erro'], fonte_protegida._ERRO_DO_LIVRO['pendente'])

    def test_a_tentativa_recusada_nao_tira_a_pendencia(self):
        corpo = self.corpo(**PROTEGIDA)
        livro.acrescentar(self.root, CASO, 'intencao', c='origens', r='O' + corpo['requisicao_id'], s=1, h='0' * 64)
        with self.assertRaisesRegex(ValueError, 'nada que permita chegar à fonte'):
            origens.registrar(self.root, {**corpo, 'url': 'https://x.example/a'}, test_origens.CONTA)
        self.assertEqual(len(livro.pendencias(self.root, CASO)), 1)
        self.assertTrue(fonte_protegida.divergencias(self.root, CASO)['todos'])

    def test_a_queda_depois_da_troca_e_a_mesma_tentativa_refeita_confirma(self):
        corpo = self.corpo(**PROTEGIDA)
        self.queda_depois_da_troca(corpo)
        [aberta] = livro.pendencias(self.root, CASO)
        self.assertEqual([(p['problema'], p['detalhe']) for p in livro.conferir(self.root, CASO)],
                         [('pendente', 'evento no lugar, falta a confirmação')])
        self.assertTrue(fonte_protegida.divergencias(self.root, CASO)['todos'])
        origens.registrar(self.root, corpo, test_origens.CONTA)  # a mesma tentativa: o evento está lá e ganha a confirmação
        self.assertEqual((self.linhas()[-1]['tipo'], self.linhas()[-1]['de']), ('confirmacao', aberta['n']))
        self.assertEqual(livro.conferir(self.root, CASO), [])
        self.assertFalse(fonte_protegida.divergencias(self.root, CASO)['todos'])

    def test_a_pessoa_nao_grava_por_cima_de_evento_que_nao_e_o_que_a_intencao_anunciou(self):
        corpo = self.corpo()
        self.queda_depois_da_troca(corpo)
        identificador = 'O' + corpo['requisicao_id']
        self.trocar_o_ultimo(identificador, url='https://tce.example/doc/trocado')
        atual = origens.COLECAO.detalhe(self.root, CASO, identificador)
        with self.assertRaisesRegex(ValueError, 'não confere com o livro de registros da apuração; nada foi salvo'):
            self.corrigir({'id': identificador, 'sha256': atual['sha256']}, tipo='download', url='https://tce.example/doc/3',
                          baixado_em=test_origens.QUANDO)
        self.assertEqual(len(eventos_da(self.pasta(identificador))), 1)
        self.assertEqual(len(livro.pendencias(self.root, CASO)), 1)

    def test_o_registro_no_disco_que_o_livro_nao_conhece_nao_recebe_gravacao(self):
        with mock.patch.object(livro_ativacao, 'ativo', return_value=False):  # gravado por fora do livro, com o caso ativo (à mão, versão antiga)
            r = self.registrar()
        self.assertEqual([(p['id'], p['problema']) for p in livro.conferir(self.root, CASO)], [(r['id'], 'registro_sem_linha')])
        with self.assertRaisesRegex(ValueError, 'não confere com o livro de registros da apuração; nada foi salvo'):
            self.corrigir(r, tipo='download', url='https://tce.example/doc/4', baixado_em=test_origens.QUANDO)
        self.assertEqual(len(eventos_da(self.pasta(r['id']))), 1)
        self.assertTrue(fonte_protegida.divergencias(self.root, CASO)['todos'])


class ForaDoCasoAtivoTest(Base):
    ativar = False

    def test_com_o_livro_inativo_a_troca_valida_ainda_tira_a_protecao(self):
        """O limite de antes do livro (o que o commit 4 fecha num caso ativo): sem a primeira passada, nada muda."""
        r = self.registrar(**PROTEGIDA)
        self.assertEqual(self.linhas(), [])
        self.trocar_o_ultimo(r['id'], **REMETENTE)
        protegidos, d = self.protecao()
        self.assertNotIn(self.doc['documento_id'], protegidos)
        self.assertFalse(d['todos'])

    def test_a_apuracao_sem_ficha_depois_da_primeira_passada_protege_todos_e_grava_como_antes(self):
        livro_ativacao.passada_da_subida(self.root, retomado={})
        livro_ativacao._caminho_da_ficha(self.root, CASO).unlink()
        self.assertEqual(livro_ativacao.estado_do_caso(self.root, CASO)['estado'], 'nao_ativado')
        linhas = len(self.linhas())
        self.registrar(**PROTEGIDA)
        self.assertEqual(len(self.linhas()), linhas)
        protegidos, d = self.protecao()
        self.assertTrue(d['todos'])
        self.assertLessEqual(self.todos, protegidos)
        self.assertEqual([(x['id'], x['documento_id']) for x in d['registros']], [(None, None)])


class MecanismoLigadoTest(Base):
    def test_origens_se_registra_no_livro_ao_ser_importado(self):
        self.assertIn('origens', livro_ativacao.MECANISMOS_LIGADOS)
        self.assertIs(livro._MECANISMOS.get('origens'), origens._pastas_do_livro)
        self.assertIs(livro._LEITORES.get('origens'), origens._leitura_do_livro)

    def test_a_ativacao_atesta_as_origens_que_ja_existiam(self):
        (self.root / 'casos' / CASO / livro.PASTA / livro.NOME).unlink()
        livro_ativacao._caminho_da_ficha(self.root, CASO).unlink()
        livro.esquecer_cache()
        r = self.registrar(**PROTEGIDA)  # gravado com o livro inativo
        livro_ativacao.ativar_caso(self.root, CASO, por='operador', razao='conferido_a_mao')
        atestado = next(l for l in self.linhas() if l['tipo'] == 'atestado')
        self.assertEqual((atestado['c'], atestado['r'], atestado['s']), ('origens', r['id'], 1))
        self.trocar_o_ultimo(r['id'], **REMETENTE)
        self.assertTrue(fonte_protegida.divergencias(self.root, CASO)['todos'])

    def test_o_verificador_do_operador_confere_origens(self):
        r = self.registrar(**PROTEGIDA)
        self.trocar_o_ultimo(r['id'], **REMETENTE)
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = verificar_livro.main([CASO, '--raiz', str(self.root)])
        self.assertEqual(codigo, 1)
        self.assertEqual([p['problema'] for p in json.loads(saida.getvalue())['problemas']], ['evento_diferente'])


if __name__ == '__main__':
    unittest.main()
