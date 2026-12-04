"""Resumo de retomada da apuração ativa (continuidade.resumo_caso) e sua rota na Mesa.

Pasta temporária com apurações sintéticas; nenhuma chamada de modelo ou de rede externa.
Cobre documentos cadastrados e pendentes, rodada e etapa concluída, quadros com pendências,
rascunhos abertos da própria conta (sem o texto), conversas interrompidas, recusa de campos,
caso na lixeira, isolamento entre contas e apurações e a recusa da rota para convidados.
"""
import hashlib
import http.client
import json
from pathlib import Path
import shutil
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from comum import escrever_json
import continuidade
import erros
from fluxo_codex import ETAPAS
import hipoteses
import lixeira
import rascunhos
from fixture_achados import Ambiente
from interface_pesquisa import Servidor
import test_autorizacao as autorizacao  # module import: its TestCases are not re-collected here

ANA = {'id': 'a1b2c3d4e5f60708', 'nome': 'Ana'}
BIA = {'id': '0807f6e5d4c3b2a1', 'nome': 'Bia'}
SEGREDO_DO_RASCUNHO = 'Texto que nunca sai do módulo de rascunhos'


class ResumoCasoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = Ambiente()
        cls.root = cls.env.root
        cls.env.caso('beta')

    @classmethod
    def tearDownClass(cls):
        cls.env.cleanup()

    def tearDown(self):
        estado = self.root / 'execucoes/alpha/R001/saidas/codex_fluxo_estado.json'
        estado.unlink(missing_ok=True)
        for pasta in (self.root / 'casos/alpha/rascunhos', self.root / 'casos/beta/rascunhos'):
            for arquivo in sorted(pasta.rglob('*.json')) if pasta.is_dir() else []:
                arquivo.unlink()

    def test_documentos_rodada_quadros_e_pendencias(self):
        resumo = continuidade.resumo_caso(self.root, 'alpha')
        self.assertEqual(resumo['caso'], 'alpha')
        self.assertEqual(resumo['documentos']['cadastrados'], 3)
        pendentes = resumo['documentos']['pendentes']
        self.assertEqual([d['nome'] for d in pendentes], ['visual.pdf'], 'o PDF em branco não tem texto extraível')
        self.assertEqual(pendentes[0]['motivo'], 'paginas_sem_texto', 'A12(b): PDF sem camada de texto; falha de extração ou ausência dela seriam outro defeito')
        rodada = resumo['rodada']
        self.assertEqual((rodada['id'], rodada['concluida'], rodada['etapa_concluida'], rodada['proxima_etapa']),
                         ('R001', False, None, ETAPAS[0]))
        self.assertEqual([q['quadro'] for q in resumo['quadros']], ['hipoteses', 'diligencias', 'tabelas'])
        self.assertTrue(all(q['erro'] is None and q['pendentes'] == 0 for q in resumo['quadros']), resumo['quadros'])
        tipos = [(p['tipo'], p['area']) for p in resumo['pendencias']]
        self.assertEqual(tipos, [('documento', 'documentos'), ('rodada', 'codex')])
        self.assertEqual(resumo['rascunhos'], [])

    def test_etapas_aceitas_mostram_o_que_foi_concluido(self):
        estado = self.root / 'execucoes/alpha/R001/saidas/codex_fluxo_estado.json'
        estado.parent.mkdir(parents=True, exist_ok=True)
        escrever_json(estado, {'etapas': {e: {} for e in ETAPAS[:3]}})
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['etapa_concluida'], rodada['proxima_etapa'], rodada['concluida']),
                         (ETAPAS[2], ETAPAS[3], False))
        escrever_json(estado, {'etapas': {e: {} for e in ETAPAS}})
        resumo = continuidade.resumo_caso(self.root, 'alpha')
        self.assertTrue(resumo['rodada']['concluida'])
        self.assertNotIn('rodada', [p['tipo'] for p in resumo['pendencias']])
        estado.write_text('{quebrado', encoding='utf-8')
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['estado_legivel'], rodada['aceitas']), (False, []))

    def publicar_revisao(self, nome, *, registros=True):
        """Uma revisão publicada na rodada: o manifesto da revisão e o registros.json de que ele guarda o hash (a publicação
        é uma troca atômica de pasta; o resumo não valida as evidências, só que a pasta é uma publicação inteira)."""
        pasta = self.root / 'execucoes/alpha/R001/saidas/achados/revisoes' / nome
        pasta.mkdir(parents=True)
        conteudo = json.dumps({'revisao': nome}).encode('utf-8')
        if registros:
            (pasta / 'registros.json').write_bytes(conteudo)
        escrever_json(pasta / 'manifesto.json', {'revisao': nome, 'caso_id': 'alpha', 'rodada': 'R001',
                                                 'registros_sha256': hashlib.sha256(conteudo).hexdigest()})
        self.addCleanup(shutil.rmtree, pasta, ignore_errors=True)

    def estado_da_mesa(self, estado=None, aceitas=(), etapa=None):
        """O arquivo de estado da Mesa (``codex_fluxo_estado.json``), com o estado e as etapas aceitas."""
        arquivo = self.root / 'execucoes/alpha/R001/saidas/codex_fluxo_estado.json'
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        escrever_json(arquivo, {'esquema': 1, 'estado': estado, 'etapa': etapa, 'etapas': {e: {} for e in aceitas}})
        return arquivo

    def test_rodada_do_agente_de_chat_com_o_briefing_publicado_esta_concluida_fora_da_mesa(self):
        # O caso relatado: revisão r3_briefing publicada e nenhuma etapa aceita no estado da Mesa.
        self.publicar_revisao('r3_briefing')
        resumo = continuidade.resumo_caso(self.root, 'alpha')
        rodada = resumo['rodada']
        self.assertEqual((rodada['aceitas'], rodada['concluida'], rodada['proxima_etapa'], rodada['etapa_concluida']),
                         ([], True, None, ETAPAS[-1]))
        self.assertEqual((rodada['feita_fora_da_mesa'], rodada['revisao_publicada']), (True, 'r3_briefing'))
        self.assertNotIn('rodada', [p['tipo'] for p in resumo['pendencias']], 'nenhuma etapa pendente que não existe')

    def test_a_mesa_ate_a_revisao_cancelada_e_o_briefing_do_agente_publicado_estao_concluidos(self):
        # O modo agente de chat depois da Mesa (MesaDoAgenteDeChatTest): a Mesa foi até a revisão e foi cancelada; o agente
        # publicou o r3_briefing, que a Mesa nunca publica. O estado da Mesa não é o da queda de uma síntese.
        self.estado_da_mesa('cancelado', ETAPAS[:5], 'revisao')
        self.assertEqual(continuidade.resumo_caso(self.root, 'alpha')['rodada']['proxima_etapa'], ETAPAS[5])
        self.publicar_revisao('r3_briefing')
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['concluida'], rodada['proxima_etapa'], rodada['feita_fora_da_mesa']), (True, None, True))
        self.assertEqual(len(rodada['aceitas']), 5, 'as etapas aceitas seguem como a Mesa as registrou')

    def test_rodada_inteira_na_mesa_nao_e_rotulada_fora_dela(self):
        self.estado_da_mesa('concluido', ETAPAS, 'sintese')
        self.publicar_revisao('r3_sintese')
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['concluida'], rodada['feita_fora_da_mesa'], rodada['revisao_publicada'], rodada['estado_da_mesa']),
                         (True, False, 'r3_sintese', 'concluido'))

    def test_mesa_que_caiu_entre_publicar_a_sintese_e_o_checkpoint_mantem_a_proxima_etapa(self):
        """B1 da Coruja: 5 etapas aceitas, a síntese em execução e a r3_sintese já publicada (fluxo_codex publica antes de
        registrar a etapa e de finalizar). Não é rodada fora da Mesa: a síntese e o finalize que faltam não podem sumir."""
        self.estado_da_mesa('executando', ETAPAS[:5], 'sintese')
        self.publicar_revisao('r3_sintese')
        resumo = continuidade.resumo_caso(self.root, 'alpha')
        rodada = resumo['rodada']
        self.assertEqual((rodada['concluida'], rodada['feita_fora_da_mesa'], rodada['proxima_etapa']), (False, False, ETAPAS[5]))
        self.assertEqual((rodada['revisao_publicada'], rodada['estado_da_mesa']), ('r3_sintese', 'executando'))
        self.assertIn(('rodada', ETAPAS[5]), [(p['tipo'], p['motivo']) for p in resumo['pendencias']])

    def test_estado_zerado_pela_queda_e_lido_da_copia_de_fecho(self):
        """J2 (Coruja on 896375d): the synthesis published, the state zeroed by a power loss and its closing copy saying the
        Mesa was in the synthesis. Read like the flow reads it (comum.ler_corrente): not 'finished outside the Mesa'."""
        import comum
        arquivo = self.estado_da_mesa('executando', ETAPAS[:5], 'sintese')
        comum.gravar_fecho(arquivo, arquivo.read_bytes())
        self.addCleanup(comum.copia_de_fecho(arquivo).unlink, missing_ok=True)
        self.publicar_revisao('r3_sintese')
        arquivo.write_bytes(b'\x00' * arquivo.stat().st_size)  # the power loss
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['estado_legivel'], rodada['estado_da_mesa']), (True, 'executando'))
        self.assertEqual((rodada['concluida'], rodada['feita_fora_da_mesa'], rodada['proxima_etapa']), (False, False, ETAPAS[5]))
        # with no readable copy either, as before: unreadable, and nothing claims the stages pending
        comum.copia_de_fecho(arquivo).unlink()
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['estado_legivel'], rodada['feita_fora_da_mesa']), (False, True))

    def test_a_mesa_interrompida_com_a_sintese_publicada_tambem_mantem_a_proxima_etapa(self):
        for estado in ('interrompido', 'falha', 'cancelado'):
            with self.subTest(estado=estado):
                self.estado_da_mesa(estado, ETAPAS[:5], 'sintese')
                if not (self.root / 'execucoes/alpha/R001/saidas/achados/revisoes/r3_sintese').exists():
                    self.publicar_revisao('r3_sintese')
                rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
                self.assertEqual((rodada['concluida'], rodada['proxima_etapa']), (False, ETAPAS[5]))

    def test_sintese_publicada_sem_estado_da_mesa_ou_com_ele_ilegivel_esta_fora_da_mesa(self):
        self.publicar_revisao('r3_sintese')
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['concluida'], rodada['feita_fora_da_mesa'], rodada['proxima_etapa']), (True, True, None))
        estado = self.estado_da_mesa('executando', ETAPAS[:2], 'busca')
        estado.write_text('{quebrado', encoding='utf-8')
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['estado_legivel'], rodada['concluida'], rodada['feita_fora_da_mesa']), (False, True, True))

    def test_a_comparacao_depois_da_sintese_entra_no_resumo(self):
        """N1 da Coruja: numa rodada de continuidade a comparação vem depois da síntese e nunca entrava no resumo."""
        self.estado_da_mesa('executando', ETAPAS, 'comparacao')
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['etapas'][-1], rodada['concluida'], rodada['proxima_etapa'], rodada['etapa_concluida']),
                         ('comparacao', False, 'comparacao', ETAPAS[-1]))
        self.estado_da_mesa('concluido', (*ETAPAS, 'comparacao'), 'comparacao')
        self.publicar_revisao('r3_sintese')
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['concluida'], rodada['feita_fora_da_mesa'], rodada['etapa_concluida']), (True, False, 'comparacao'))
        self.estado_da_mesa('executando', ETAPAS, 'sintese')  # sem comparação no estado: as seis etapas de sempre
        self.assertEqual(continuidade.resumo_caso(self.root, 'alpha')['rodada']['etapas'], list(ETAPAS))

    def test_pasta_de_revisao_sem_o_registros_ou_com_o_hash_errado_nao_e_publicacao(self):
        """N2 da Coruja: só a existência do manifesto não basta; o manifesto precisa nomear a revisão e o hash dos registros."""
        self.publicar_revisao('r3_briefing', registros=False)  # o manifesto sem o registros.json
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['concluida'], rodada['proxima_etapa'], rodada['revisao_publicada']), (False, ETAPAS[0], None))
        pasta = self.root / 'execucoes/alpha/R001/saidas/achados/revisoes/r3_briefing'
        (pasta / 'registros.json').write_text('{"revisao": "outro"}', encoding='utf-8')  # com o hash errado
        self.assertFalse(continuidade.resumo_caso(self.root, 'alpha')['rodada']['concluida'])
        (pasta / 'registros.json').write_text(json.dumps({'revisao': 'r3_briefing'}), encoding='utf-8')  # o que o manifesto guarda
        self.assertTrue(continuidade.resumo_caso(self.root, 'alpha')['rodada']['concluida'])
        manifesto = json.loads((pasta / 'manifesto.json').read_text(encoding='utf-8'))
        escrever_json(pasta / 'manifesto.json', {**manifesto, 'rodada': 'R999'})  # de outra rodada
        self.assertFalse(continuidade.resumo_caso(self.root, 'alpha')['rodada']['concluida'])

    def test_revisao_intermediaria_publicada_nao_conclui_a_rodada(self):
        for nome in ('r1_busca', 'r2_revisao'):
            self.publicar_revisao(nome)
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['concluida'], rodada['proxima_etapa'], rodada['feita_fora_da_mesa'], rodada['revisao_publicada']),
                         (False, ETAPAS[0], False, None))

    def test_estado_ilegivel_com_o_briefing_publicado_continua_concluida(self):
        estado = self.root / 'execucoes/alpha/R001/saidas/codex_fluxo_estado.json'
        estado.parent.mkdir(parents=True, exist_ok=True)
        estado.write_text('{quebrado', encoding='utf-8')
        self.publicar_revisao('r3_briefing')
        rodada = continuidade.resumo_caso(self.root, 'alpha')['rodada']
        self.assertEqual((rodada['estado_legivel'], rodada['concluida'], rodada['proxima_etapa']), (False, True, None))

    def test_rascunhos_da_conta_sem_texto_e_isolados(self):
        rascunhos.salvar(self.root, 'alpha', ANA, 'pergunta', 0, {'pergunta': SEGREDO_DO_RASCUNHO})
        rascunhos.salvar(self.root, 'alpha', ANA, 'quadro-diligencias', 0, {'diligencias_acao': 'Pedir contrato'})
        rascunhos.salvar(self.root, 'beta', ANA, 'caderno/N0001', 0, {'texto': 'Outra apuração'})
        rascunhos.salvar(self.root, 'alpha', BIA, 'caderno/N0002', 0, {'texto': 'Nota da Bia'})
        resumo = continuidade.resumo_caso(self.root, 'alpha', ANA)
        self.assertEqual(sorted((r['tela'], r['area']) for r in resumo['rascunhos']),
                         [('pergunta', 'codex'), ('quadro-diligencias', 'diligencias')])
        bruto = json.dumps(resumo, ensure_ascii=False)
        for texto in (SEGREDO_DO_RASCUNHO, 'Pedir contrato', 'Outra apuração', 'Nota da Bia'):
            self.assertNotIn(texto, bruto)
        self.assertEqual([r['tela'] for r in continuidade.resumo_caso(self.root, 'alpha', BIA)['rascunhos']],
                         ['caderno/N0002'])
        self.assertEqual(continuidade.resumo_caso(self.root, 'alpha')['rascunhos'], [], 'modo local: dono próprio')
        self.assertEqual(sum(p['tipo'] == 'rascunho' for p in resumo['pendencias']), 2)

    def test_area_de_cada_tela_de_rascunho(self):
        casos = {'pergunta': 'codex', 'pergunta/' + 'a' * 32: 'codex', 'quadro-diligencias/0123abcd': 'diligencias',
                 'quadro-diligencias-resposta/0123abcd': 'diligencias', 'quadro-revisao/0123abcd': 'achados',
                 'quadro-caderno': 'apuracao', 'caderno/N0001': 'apuracao'}
        self.assertEqual({tela: continuidade._area_rascunho(tela) for tela in casos}, casos)

    def test_conversas_interrompidas_viram_pendencia(self):
        conversas = [{'id': 'a' * 32, 'titulo': 'Primeira', 'rodada': 'R001', 'retomavel': True},
                     {'id': 'b' * 32, 'titulo': 'Concluída', 'rodada': 'R001', 'retomavel': False}]
        resumo = continuidade.resumo_caso(self.root, 'alpha', conversas=conversas)
        self.assertEqual([c['id'] for c in resumo['conversas_interrompidas']], ['a' * 32])
        self.assertIn(('conversa', 'a' * 32, 'codex'), [(p['tipo'], p['id'], p['area']) for p in resumo['pendencias']])

    def test_quadro_ilegivel_nao_esconde_os_demais(self):
        with patch.object(hipoteses, 'listar', side_effect=ValueError('Histórico divergente.')):
            resumo = continuidade.resumo_caso(self.root, 'alpha')
        quadros = {q['quadro']: q for q in resumo['quadros']}
        self.assertEqual(quadros['hipoteses']['erro'], 'ilegivel', 'código fixo, sem o texto da exceção')
        self.assertEqual((quadros['diligencias']['erro'], quadros['tabelas']['erro']), (None, None))
        self.assertIn(('quadro', 'hipoteses', 'erro'), [(p['tipo'], p['id'], p['motivo']) for p in resumo['pendencias']])

    def test_pedido_invalido_e_caso_na_lixeira(self):
        chamadas = []
        listar = lambda caso: chamadas.append(caso) or []
        for pedido, codigo in (({'caso': 'alpha', 'conteudo': 1}, 'resumo_campos_invalidos'),
                               ({'caso': '../alpha'}, 'resumo_sem_caso'), ({}, 'resumo_sem_caso'), ([], 'resumo_campos_invalidos')):
            with self.assertRaises(ValueError) as ctx:
                continuidade.executar_resumo(self.root, pedido, listar_conversas=listar)
            self.assertEqual(erros.codigo_de(str(ctx.exception))[0], codigo, pedido)
        self.assertEqual(chamadas, [], 'as conversas só são listadas depois de validar o pedido')
        self.assertEqual(continuidade.executar_resumo(self.root, {'caso': 'alpha'}, listar_conversas=listar)['caso'], 'alpha')
        self.assertEqual(chamadas, ['alpha'])
        # A12(a): a recusa vem da lixeira de verdade (registro em disco), não de qualquer ValueError, e só vale para a apuração apagada.
        item = lixeira.adicionar(self.root, 'caso', 'beta', 'Beta')
        try:
            for chamada in (lambda: continuidade.executar_resumo(self.root, {'caso': 'beta'}),
                            lambda: continuidade.resumo_caso(self.root, 'beta')):
                with self.assertRaisesRegex(ValueError, 'está na lixeira') as ctx:
                    chamada()
                self.assertIn('Restaure', str(ctx.exception), 'a mensagem diz o que fazer')
            self.assertEqual(continuidade.resumo_caso(self.root, 'alpha')['caso'], 'alpha', 'a outra apuração segue disponível')
        finally:
            lixeira.restaurar(self.root, item['id'])
        self.assertEqual(continuidade.resumo_caso(self.root, 'beta')['caso'], 'beta', 'restaurada, a apuração volta')


class ResumoRotaTest(unittest.TestCase):
    """Modo local: a rota devolve o resumo e recusa campos fora do pedido."""

    @classmethod
    def setUpClass(cls):
        cls.env = Ambiente()
        cls.root = cls.env.root

    @classmethod
    def tearDownClass(cls):
        cls.env.cleanup()

    def setUp(self):
        self.server = Servidor(('127.0.0.1', 0), self.root)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), thread.join(3)))

    def post(self, op, data):
        con = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=15)
        con.request('POST', '/api/' + op, body=json.dumps(data), headers={
            'Content-Type': 'application/json', 'Origin': self.server.origin, 'X-Session-Token': self.server.token})
        response = con.getresponse()
        body = json.loads(response.read() or b'{}')
        con.close()
        return response.status, body

    def test_rota_devolve_resumo_e_recusa_campos(self):
        con = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=15)
        con.request('GET', '/api/integracao', headers={'Origin': self.server.origin, 'X-Session-Token': self.server.token})
        integracao = json.loads(con.getresponse().read())
        con.close()
        self.assertIs(integracao.get('continuidade_resumo'), True, 'a Interface detecta a rota pela integração')
        status, body = self.post('continuidade-resumo', {'caso': 'alpha'})
        self.assertEqual(status, 200, body)
        bruto = json.dumps(body).lower()
        for proibido in ('chave', 'api_key', 'token', 'segredo', 'sk-'):
            self.assertNotIn(proibido, bruto, 'o resumo não leva nenhum dado de chave')
        self.assertEqual((body['caso'], body['documentos']['cadastrados'], body['rodada']['id']), ('alpha', 3, 'R001'))
        self.assertEqual(body['conversas_interrompidas'], [])
        status, body = self.post('continuidade-resumo', {'caso': 'alpha', 'tela': 'pergunta'})
        self.assertEqual((status, body['codigo']), (400, 'resumo_campos_invalidos'), body)


class ResumoContasTest(autorizacao.Http):
    """Modo hospedado: sem sessão 401; convidado não alcança o resumo; cada conta vê os próprios rascunhos."""

    def test_convidado_recusado_e_rascunhos_da_conta(self):
        status, _, _ = self.request('POST', '/api/continuidade-resumo', json.dumps({'caso': 'alpha'}),
                                    {'Content-Type': 'application/json', 'Origin': autorizacao.ORIGEM})
        self.assertEqual(status, 401)
        status, body = self.post(self.ana, 'continuidade-resumo', {'caso': 'alpha'})
        self.assertEqual((status, body['codigo']), (403, 'operacao_proibida'), body)
        pedido = {'caso': 'alpha', 'tela': 'pergunta', 'versao': 0, 'conteudo': {'texto': 'Pergunta da Ana?'}}
        self.assertEqual(self.post(self.ana, 'rascunhos-salvar', pedido)[0], 200)
        status, body = self.post(self.admin, 'continuidade-resumo', {'caso': 'alpha'})
        self.assertEqual(status, 200, body)
        self.assertEqual(body['rascunhos'], [], 'a editora não vê o rascunho da Ana')

    def test_dois_administradores_tem_rascunhos_e_resumos_isolados_por_conta(self):
        """A12(c): no modo hospedado duas contas de administração não se enxergam: salvar, ler, resumir e descartar são por conta."""
        segunda = self.entrar_nova('Editora Dois', 'editora2')
        pedido = lambda texto, versao=0: {'caso': 'alpha', 'tela': 'pergunta', 'versao': versao, 'conteudo': {'pergunta': texto}}
        self.assertEqual(self.post(self.admin, 'rascunhos-salvar', pedido('Pergunta da primeira editora'))[0], 200)
        status, body = self.post(segunda, 'rascunhos-salvar', pedido('Pergunta da segunda editora'))
        self.assertEqual((status, body['versao']), (200, 1), 'a segunda começa do zero: o rascunho da primeira não é dela')
        lidos = {nome: self.post(sessao, 'rascunhos-ler', {'caso': 'alpha', 'tela': 'pergunta'})[1]['conteudo']
                 for nome, sessao in (('primeira', self.admin), ('segunda', segunda))}
        self.assertEqual(lidos, {'primeira': {'pergunta': 'Pergunta da primeira editora'}, 'segunda': {'pergunta': 'Pergunta da segunda editora'}})
        for sessao, outro in ((self.admin, 'segunda editora'), (segunda, 'primeira editora')):
            status, resumo = self.post(sessao, 'continuidade-resumo', {'caso': 'alpha'})
            self.assertEqual(status, 200, resumo)
            self.assertEqual([r['tela'] for r in resumo['rascunhos']], ['pergunta'], 'cada uma vê só o próprio rascunho')
            self.assertNotIn(outro, json.dumps(resumo, ensure_ascii=False).lower(), 'e nunca o texto de ninguém')
        self.assertEqual(self.post(self.admin, 'rascunhos-descartar', {'caso': 'alpha', 'tela': 'pergunta', 'versao': 1})[0], 200)
        status, resumo = self.post(segunda, 'continuidade-resumo', {'caso': 'alpha'})
        self.assertEqual([r['tela'] for r in resumo['rascunhos']], ['pergunta'], 'descartar o da primeira não toca o da segunda')
        status, resumo = self.post(self.admin, 'continuidade-resumo', {'caso': 'alpha'})
        self.assertEqual(resumo['rascunhos'], [])

    def entrar_nova(self, nome, login):
        self.conta(nome, login, papel='admin')
        return self.entrar(login)


if __name__ == '__main__':
    unittest.main()
