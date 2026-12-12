"""Travessia entre redações: o que a matriz não expressa (contrato de contas, seção 5.17, itens 6 e 7).

Duas redações no mesmo servidor (``cenario_redacoes``). As contas de Alfa usam os ids de verdade da Beta Sentinela
(apuração, conversa, item da lixeira, lote, conta) e precisam receber, byte a byte, a resposta de um id que não
existe; nenhuma listagem pode trazer nome, título, arquivo ou id da outra redação. Mais as invariantes: fora do modo
local ninguém tem "todas as apurações", apuração sem posse não é alcançada por ninguém e nenhuma rota lê o papel.
Sem modelo e sem rede.
"""
import base64
import json
from pathlib import Path
import re
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import acesso
import autorizacao
import cenario_redacoes as cenario
import interface_pesquisa
from comum import escrever_json
from criar_caso import criar_caso
from test_acesso import SENHA

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
CONTAS_DE_ALFA = ('dono', 'editor', 'reporter', 'reporter2', 'leitor', 'convidado')
INEXISTENTE = 'apuracao_' + 'e' * 32


def do_cenario(ids):
    """Without the cases another test of this class created in the Mesa (their ids are chosen by the server)."""
    return sorted(i for i in ids if not i.startswith('apuracao_'))


class TravessiaTest(cenario.DuasRedacoes):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lotes = {caso: cls._lote(caso) for caso in ('alpha', 'beta')}
        cls.sentinelas = (*cls.sentinelas, cls.lotes['beta'])

    @classmethod
    def _lote(cls, caso):
        """A finished batch of the extraction queue, written as the queue writes it (state only, no file)."""
        lote = uuid.uuid4().hex
        pasta = cls.root / 'casos' / '.fila' / lote
        escrever_json(pasta / 'pedido.json', {'caso': caso, 'operacao': 'cadastrar', 'recebido_em_utc': '2026-11-22T10:00:00+00:00'})
        escrever_json(pasta / 'estado.json', {'lote': lote, 'estado': 'publicado', 'arquivos': [],
                                              'atualizado_em_utc': '2026-11-22T10:00:01+00:00',
                                              'recibo': {'arquivo_recibo': f'casos/{caso}/recibo.json', 'recebidos': 1}})
        return lote

    def igual_ao_inexistente(self, quem, operacao, com_id, com_inexistente):
        real, falso = self.post(quem, operacao, com_id), self.post(quem, operacao, com_inexistente)
        self.assertEqual((real[0], real[2]), (falso[0], falso[2]), f'{operacao} distingue o que existe em outra redação')
        self.assertGreaterEqual(real[0], 400)
        self.sem_sentinela(real[2], operacao)
        return real

    # --- listagens ------------------------------------------------------------------------------

    def test_catalogo_so_traz_o_alcance_de_cada_conta_mesmo_com_titulo_igual_na_outra_redacao(self):
        esperado = {'dono': ['alpha', 'delta', 'gama'], 'editor': ['alpha'], 'reporter': ['alpha', 'gama'],
                    'reporter2': ['delta', 'gama'], 'leitor': ['alpha'], 'convidado': ['alpha'], 'dono_b': ['beta'],
                    'reporter_b': ['beta']}
        for quem, casos in esperado.items():
            with self.subTest(quem=quem):
                status, corpo, bruto = self.get(quem, '/api/catalogo')
                self.assertEqual((status, do_cenario(c['id'] for c in corpo['casos'])), (200, casos))
                if quem in CONTAS_DE_ALFA:
                    self.sem_sentinela(bruto)
        titulos = {c['id']: c['titulo'] for c in self.get('dono', '/api/catalogo')[1]['casos']}
        self.assertEqual(titulos['gama'], self.get('dono_b', '/api/catalogo')[1]['casos'][0]['titulo'])  # same title, two newsrooms

    def test_gerenciar_listar_nao_traz_lixeira_nem_apuracao_da_outra_redacao(self):
        de_alfa, de_beta = self.item_na_lixeira('alpha'), self.item_na_lixeira('beta')
        status, corpo, bruto = self.post('dono', 'gerenciar-listar', {})
        self.assertEqual(status, 200, bruto[:200])
        self.assertEqual(do_cenario(c['id'] for c in corpo['casos']), ['alpha', 'delta', 'gama'])
        ids = {i['id'] for i in corpo['lixeira']}
        self.assertIn(de_alfa, ids)
        self.assertNotIn(de_beta, ids)
        self.assertTrue(all(i['caso'] in cenario.CASOS_A for i in corpo['lixeira']))
        self.sem_sentinela(bruto)
        self.assertNotIn(de_beta, bruto.decode('utf-8'))
        self.assertEqual({i['caso'] for i in self.post('dono_b', 'gerenciar-listar', {})[1]['lixeira']}, {'beta'})
        # The reporter who does not take part in alpha does not see alpha's trash either.
        self.assertNotIn(de_alfa, {i['id'] for i in self.post('reporter2', 'gerenciar-listar', {})[1]['lixeira']})

    def test_fila_so_mostra_lotes_ao_alcance_e_lote_de_outra_redacao_responde_como_inexistente(self):
        status, corpo, bruto = self.get('dono', '/api/fila')
        self.assertEqual((status, [l['lote'] for l in corpo['lotes'] if l['caso'] in cenario.CASOS_A]), (200, [self.lotes['alpha']]))
        self.assertTrue(all(l['caso'] != 'beta' for l in corpo['lotes']))
        self.assertNotIn('arquivo_recibo', bruto.decode('utf-8'))  # no path of the server in the receipt
        self.sem_sentinela(bruto)
        self.assertEqual(self.get('leitor', f'/api/fila?lote={self.lotes["alpha"]}')[1]['lote']['caso'], 'alpha')
        nao_existe = self.get('dono', '/api/fila?lote=' + 'e' * 32)
        for quem, lote in (('dono', 'beta'), ('reporter2', 'alpha'), ('convidado', 'beta')):
            with self.subTest(quem=quem, lote=lote):
                real = self.get(quem, f'/api/fila?lote={self.lotes[lote]}')
                self.assertEqual((real[0], real[2]), (nao_existe[0], nao_existe[2]))
                self.assertEqual(real[0], 400)
        self.assertEqual(self.get('dono', '/api/fila?caso=beta')[0], 404)
        self.assertEqual(self.get('dono', '/api/fila?caso=beta')[2], self.get('dono', f'/api/fila?caso={INEXISTENTE}')[2])
        self.assertEqual([l['lote'] for l in self.get('dono_b', '/api/fila')[1]['lotes']], [self.lotes['beta']])

    def test_contas_e_eventos_listados_sao_so_os_da_propria_redacao(self):
        status, corpo, bruto = self.post('dono', 'equipe-listar', {})
        self.assertEqual(status, 200)
        self.assertEqual({c['login'] for c in corpo['pessoas']},
                         {'dona.alfa', 'edu.editor', 'rita.reporter', 'rui.reporter', 'leo.leitor', 'cora.convidada'})
        self.assertEqual({c['papel'] for c in corpo['pessoas']}, {'dono', 'editor', 'reporter', 'leitor', 'convidado'})
        self.sem_sentinela(bruto)
        status, atividade, bruto = self.post('dono', 'equipe-atividade', {'limite': 200})
        self.assertEqual(status, 200)
        self.assertFalse({self.ids['dono_b'], self.ids['reporter_b']} & {e['conta'] for e in atividade['eventos']})
        self.sem_sentinela(bruto)
        self.assertEqual({c['login'] for c in self.post('dono_b', 'equipe-listar', {})[1]['pessoas']},
                         {'dono.sentinela', 'rep.sentinela'})

    # --- cada resolvedor com id da outra redação -------------------------------------------------

    def test_as_cinco_causas_de_caso_indisponivel_respondem_igual_byte_a_byte(self):
        arquivo = self.root / 'orfa.txt'
        arquivo.write_text('Orfanato sintético.\n', encoding='utf-8')
        criar_caso(self.root, 'orfa', 'Caso sem posse', [arquivo], 'sinteticos')  # created at the terminal: no ownership
        self.assertIsNone(acesso.posse(self.root, 'orfa'))
        referencia = self.post('editor', 'analises', {'caso': INEXISTENTE})
        self.assertEqual((referencia[0], referencia[1]),
                         (404, {'estado': 'indisponivel', 'codigo': 'caso_indisponivel',
                                'erro': 'Apuração indisponível para esta conta.'}))
        causas = {'outra redação': 'beta', 'sem participação': 'gama', 'sem posse': 'orfa', 'id malformado': '../beta',
                  'id que não é texto': 123, 'id vazio': '', 'sem id': None}
        for operacao in ('analises', 'apuracao-notas', 'original', 'achados-revisao-salvar', 'caso-participantes',
                         'rascunhos-listar', 'codex-listar', 'codex-perguntar', 'evidencia-buscar',
                         'sugestoes-listar', 'sugestoes-descartar', 'mapa-entidade-detalhe',
                         'comparar-processos', 'lai-perfis', 'lai-calcular', 'lai-listar', 'lai-detalhe',
                         'lai-criar', 'lai-evento', 'lai-texto-recurso', 'lai-duplicar', 'redacao-pendencias', 'redacao-justificar',
                         'publicacao-listar', 'publicacao-ver', 'publicacao-registrar', 'publicacao-corrigir', 'origem-listar', 'ocr-listar', 'ocr-conferir', 'outro-lado-listar', 'outro-lado-registrar', 'dossie-resumo',
                         'dossie-geracoes', 'dossie-gerar-interno', 'dossie-tarjas', 'dossie-entregas', 'dossie-tarja', 'dossie-gerar-entrega'):  # as do editor; as que ele não alcança dão 403 antes
            for causa, caso in causas.items():
                with self.subTest(operacao=operacao, causa=causa):
                    resposta = self.post('editor', operacao, {'caso': caso, 'pergunta': 'x'} if operacao == 'codex-perguntar'
                                         else {'caso': caso})
                    self.assertEqual((resposta[0], resposta[2]), (referencia[0], referencia[2]))
        for quem in CONTAS_DE_ALFA:  # nobody reaches the case without ownership, not even the dono
            self.assertEqual(self.post(quem, 'codex-listar', {'caso': 'orfa'})[2], referencia[2], quem)
        self.assertEqual(self.post('dono_b', 'codex-listar', {'caso': 'orfa'})[2], referencia[2])

    def test_conversa_de_outra_redacao_responde_como_conversa_inexistente(self):
        de_beta = self.conversas['equipe', 'beta']
        for quem in ('dono', 'reporter', 'leitor', 'convidado'):
            for operacao in ('codex-eventos', 'codex-cancelar', 'codex-retomar', 'codex-original'):
                with self.subTest(quem=quem, operacao=operacao):
                    extra = {} if operacao == 'codex-retomar' else {'referencia': '0' * 64} if operacao == 'codex-original' else {}
                    real = self.igual_ao_inexistente(quem, operacao, {'conversa': de_beta, **extra}, {'conversa': 'e' * 32, **extra})
                    self.assertEqual((real[0], real[1]['codigo']), (400, 'conversa_indisponivel'))

    def test_conversa_de_uma_apuracao_nao_serve_em_outra_nem_para_mandar_a_lixeira(self):
        de_gama, de_beta = self.conversas['equipe', 'gama'], self.conversas['equipe', 'beta']
        for conversa in (de_gama, de_beta, 'e' * 32):
            with self.subTest(conversa=conversa[:6]):
                excluir = self.post('dono', 'excluir', {'tipo': 'conversa', 'caso': 'alpha', 'conversa': conversa})
                self.assertEqual((excluir[0], excluir[1]['codigo']), (400, 'conversa_indisponivel'))
                perguntar = self.post('dono', 'codex-perguntar', {'caso': 'alpha', 'pergunta': 'x', 'conversa': conversa})
                self.assertEqual((perguntar[0], perguntar[2]), (excluir[0], excluir[2]))
        self.assertTrue((self.root / 'conversas' / de_beta / 'conversa.json').is_file())
        self.assertEqual(self.get('dono_b', '/api/catalogo')[0], 200)

    def test_item_da_lixeira_de_outra_redacao_responde_como_item_inexistente_e_continua_la(self):
        de_beta = self.item_na_lixeira('beta')
        for operacao, extra in (('restaurar', {}), ('lixeira-alcance', {}), ('lixeira-apagar', {'nome': 'R999', 'confirmacao': 'x'})):
            with self.subTest(operacao=operacao):
                self.igual_ao_inexistente('dono', operacao, {'item': de_beta, **extra}, {'item': 'e' * 32, **extra})
        self.assertIn(de_beta, {i['id'] for i in self.post('dono_b', 'gerenciar-listar', {})[1]['lixeira']})
        self.assertEqual(self.post('dono_b', 'restaurar', {'item': de_beta})[0], 200)  # and its owner still restores it

    def test_referencia_de_evidencia_de_outra_apuracao_dentro_de_um_corpo_valido_e_recusada(self):
        referencia = {'tipo': 'humana', 'caso_id': 'beta', 'registro_id': 'N' + '0' * 32, 'sha256': '0' * 64, 'fonte': 0}
        status, corpo, bruto = self.post('dono', 'comparar-evidencias', {'caso': 'alpha', 'a': referencia, 'b': referencia})
        self.assertEqual(status, 400, bruto[:200])
        self.sem_sentinela(bruto)
        status, _, bruto = self.post('dono', 'comparar-documentos', {'caso': 'alpha', 'rodada': 'R001', 'documento_a': 'D001',
                                                                     'documento_b': 'D001'})
        self.sem_sentinela(bruto)

    def test_item_de_quadro_de_outra_redacao_no_seletor_de_evidencia_responde_como_inexistente(self):
        criado = self.post('dono_b', 'hipoteses-criar', {'caso': 'beta', 'requisicao_id': uuid.uuid4().hex,
                                                         'enunciado': 'Hipótese sintética da Beta Sentinela.'})
        self.assertEqual(criado[0], 200, criado[2][:200])
        de_beta = criado[1]['id']
        self.igual_ao_inexistente('dono', 'evidencia-buscar', {'caso': 'alpha', 'item': {'quadro': 'hipoteses', 'id': de_beta}},
                                  {'caso': 'alpha', 'item': {'quadro': 'hipoteses', 'id': 'H' + 'e' * 32}})
        status, _, bruto = self.post('dono', 'evidencia-buscar', {'caso': 'alpha', 'texto': 'Sentinela'})
        self.assertEqual(status, 200, bruto[:200])
        self.sem_sentinela(bruto)
        self.assertNotIn(de_beta, bruto.decode('utf-8'))

    def test_conta_de_outra_redacao_responde_como_conta_inexistente_na_equipe(self):
        de_beta, nao_existe = self.ids['reporter_b'], '0123456789abcdef'
        antes = self.post('dono', 'caso-participantes', {'caso': 'alpha'})[1]
        for operacao in ('caso-incluir', 'caso-retirar', 'caso-responsavel'):
            with self.subTest(operacao=operacao):
                real = self.igual_ao_inexistente('dono', operacao, {'caso': 'alpha', 'conta': de_beta},
                                                 {'caso': 'alpha', 'conta': nao_existe})
                self.assertEqual(real[1]['erro'], 'Conta não encontrada.')
        for operacao, extra in (('equipe-papel', {'papel': 'leitor'}), ('equipe-desativar', {}), ('equipe-reativar', {}),
                                ('equipe-teto', {'teto_brl': '10'}), ('equipe-remover', {'senha': SENHA})):
            with self.subTest(operacao=operacao):
                real = self.igual_ao_inexistente('dono', operacao, {'conta': de_beta, **extra}, {'conta': nao_existe, **extra})
                self.assertEqual(real[1]['erro'], 'Conta não encontrada.')
        self.assertEqual(self.post('dono', 'caso-participantes', {'caso': 'alpha'})[1], antes)
        self.assertEqual(self.post('reporter_b', 'codex-status', {})[0], 200)  # still active, same session, same name
        self.assertEqual(self.get('reporter_b', '/api/sessao')[1]['conta']['nome'], 'Reporter Sentinela')
        # Cases of the other newsroom cannot be given to anybody, and the refusal is the one of a case that does not exist.
        self.igual_ao_inexistente('dono', 'equipe-convidar', {'email': 'nova@exemplo.test', 'papel': 'leitor', 'casos': ['beta']},
                                  {'email': 'nova@exemplo.test', 'papel': 'leitor', 'casos': [INEXISTENTE]})
        self.igual_ao_inexistente('dono', 'caso-incluir', {'caso': 'beta', 'conta': self.ids['leitor']},
                                  {'caso': INEXISTENTE, 'conta': self.ids['leitor']})
        self.assertEqual(self.post('dono', 'equipe-listar', {})[1]['convites'], [])

    def test_email_de_outra_redacao_nao_e_confirmado_por_nenhuma_operacao_de_contas(self):
        # The e-mail is unique in the installation: "this address already has an account" would tell Alfa that Beta
        # has it. An invitation and a change of the own e-mail answer the same for an address of Beta and a free one.
        _, token, _ = acesso.convidar(self.root, self.b, self.ids['dono_b'], 'pessoa@sentinela.example', 'leitor', ['beta'])
        acesso.aceitar_convite(self.root, token, 'Pessoa Sentinela', SENHA)
        respostas = {}
        for rotulo, email in (('de Beta', 'pessoa@sentinela.example'), ('livre', 'livre@exemplo.test')):
            convite = self.post('dono', 'equipe-convidar', {'email': email, 'papel': 'leitor', 'casos': ['alpha']})
            self.sem_sentinela(convite[2].replace(email.encode('utf-8'), b''), f'equipe-convidar {rotulo}')
            respostas[rotulo] = (convite[0], set(convite[1]), set(convite[1]['convite']),
                                 {k: v for k, v in convite[1]['convite'].items() if k in ('papel', 'casos', 'estado', 'envio')})
        self.assertEqual(respostas['de Beta'], respostas['livre'], 'a resposta do convite depende de o e-mail ter conta em outra redação')
        self.assertEqual(respostas['livre'][0], 200)
        pendentes = {c['email'] for c in self.post('dono', 'equipe-listar', {})[1]['convites']}
        self.assertLessEqual({'pessoa@sentinela.example', 'livre@exemplo.test'}, pendentes)  # both listed alike
        trocas = {rotulo: self.post('leitor' if rotulo == 'de Beta' else 'editor', 'conta-email-trocar', {'email': email, 'senha': SENHA})
                  for rotulo, email in (('de Beta', 'pessoa@sentinela.example'), ('livre', 'outro.livre@exemplo.test'))}
        self.assertEqual({r: (t[0], set(t[1]), t[1]['estado']) for r, t in trocas.items()}['de Beta'],
                         (trocas['livre'][0], set(trocas['livre'][1]), trocas['livre'][1]['estado']))
        self.assertEqual(acesso.organizacao_da_conta(self.root, self.ids['dono_b']), self.b)
        for convite in self.post('dono', 'equipe-listar', {})[1]['convites']:  # leave the scenario as it was
            self.post('dono', 'equipe-convite-cancelar', {'convite': convite['id']})
        self.assertEqual(self.post('dono_b', 'codex-status', {})[0], 200)

    def test_mesmos_ids_internos_nas_duas_redacoes_nao_se_misturam(self):
        nota = {'requisicao_id': 'a' * 32, 'titulo': 'Nota', 'texto': 'Texto.'}
        de_beta = self.post('dono_b', 'apuracao-nota-salvar', {'caso': 'beta', **nota, 'texto': 'Anotação Betabetico reservada.'})
        de_alfa = self.post('dono', 'apuracao-nota-salvar', {'caso': 'alpha', **nota, 'texto': 'Anotação de Alfa.'})
        self.assertEqual((de_beta[0], de_alfa[0]), (200, 200), (de_beta[2][:200], de_alfa[2][:200]))
        self.assertEqual(de_alfa[1]['nota']['id'], de_beta[1]['nota']['id'])  # the same internal id in two cases
        lida = self.post('editor', 'apuracao-nota', {'caso': 'alpha', 'nota_id': de_alfa[1]['nota']['id']})
        self.sem_sentinela(lida[2])
        self.sem_sentinela(self.post('editor', 'apuracao-notas', {'caso': 'alpha'})[2])
        da_dona = self.post('dono', 'apuracao-nota', {'caso': 'alpha', 'nota_id': de_alfa[1]['nota']['id']})[2].decode('utf-8')
        self.assertIn('Anotação de Alfa.', da_dona)
        do_dono_b = self.post('dono_b', 'apuracao-nota', {'caso': 'beta', 'nota_id': de_beta[1]['nota']['id']})[2].decode('utf-8')
        self.assertIn('Betabetico', do_dono_b)  # each one reads its own, under the same id
        self.assertEqual(de_alfa[1]['nota']['criado_por']['nome'], 'Dona Alfa')

    def test_o_editor_so_comenta_o_texto_e_o_repórter_escreve_pela_sessao(self):
        """P54: pelo servidor, o editor recebe 403 em escrever, nova versão e ligar evidência, sem mexer nos dados; a revisão humana e as
        contagens da fila continuam dele. O repórter escreve e não revisa."""
        antes = self.retrato()
        base = self.post('editor', 'redacao-pendencias', {'caso': 'alpha'})[1]  # o que outros testes da classe já deixaram na apuração
        corpo = {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'titulo': 'Texto', 'texto': 'O valor foi pago em 2021.'}
        for operacao in ('redacao-criar', 'redacao-nova-versao', 'redacao-vincular'):
            with self.subTest(operacao=operacao):
                recusa = self.post('editor', operacao, {**corpo, 'id': 'C' + 'a' * 32, 'anterior_sha256': 'a' * 64})
                self.assertEqual((recusa[0], recusa[1].get('codigo')), (403, 'operacao_proibida'), recusa[2][:200])
        self.assertEqual(self.retrato(), antes, 'uma recusa mexeu nos dados')
        criado = self.post('reporter', 'redacao-criar', corpo)
        self.assertEqual(criado[0], 200, criado[2][:300])
        pedido = {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'id': criado[1]['id'], 'anterior_sha256': criado[1]['sha256'],
                  'afirmacao_id': criado[1]['afirmacoes'][0]['id'], 'decisao': 'precisa_de_ajuste', 'observacao_revisao': 'Falta a fonte.'}
        self.assertEqual(self.post('reporter', 'redacao-revisar', pedido)[0], 403)
        revisado = self.post('editor', 'redacao-revisar', pedido)
        self.assertEqual(revisado[0], 200, revisado[2][:300])
        for quem in ('editor', 'reporter', 'leitor', 'dono'):
            contagem = self.post(quem, 'redacao-pendencias', {'caso': 'alpha'})
            self.assertEqual((contagem[0], contagem[1]['pedidos_abertos'], contagem[1]['a_revisar']), (200, base['pedidos_abertos'] + 1, base['a_revisar']), quem)
            self.sem_sentinela(contagem[2], quem)
        self.assertEqual(self.post('convidado', 'redacao-pendencias', {'caso': 'alpha'})[0], 403)

    def test_o_tipo_de_enunciado_e_do_repórter_e_a_justificativa_e_do_editor_pela_sessao(self):
        """Dossiê (R-DOS-3): quem escreve classifica a frase; quem revisa justifica a que não tem documento. O inverso é 403."""
        criado = self.post('reporter', 'redacao-criar', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'titulo': 'Texto',
                                                         'texto': 'O valor foi pago em 2021.'})
        self.assertEqual(criado[0], 200, criado[2][:300])
        base = {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'id': criado[1]['id'], 'anterior_sha256': criado[1]['sha256'],
                'afirmacao_id': criado[1]['afirmacoes'][0]['id']}
        classificar = {**base, 'tipo': 'opiniao'}
        justificar = {**base, 'justificativa': {'tipo': 'fato_notorio', 'motivo': 'Notório.'}}
        antes = self.retrato()
        for quem in ('editor', 'leitor', 'convidado'):
            self.assertEqual(self.post(quem, 'redacao-classificar', classificar)[0], 403, quem)
        for quem in ('reporter', 'leitor', 'convidado'):
            self.assertEqual(self.post(quem, 'redacao-justificar', justificar)[0], 403, quem)
        self.assertEqual(self.retrato(), antes, 'uma recusa mexeu nos dados')
        feito = self.post('reporter', 'redacao-classificar', classificar)
        self.assertEqual(feito[0], 200, feito[2][:300])
        self.assertEqual(feito[1]['afirmacoes'][0]['enunciado']['marca']['autor'], 'Rita Reporter')
        justificado = self.post('editor', 'redacao-justificar', {**justificar, 'requisicao_id': uuid.uuid4().hex, 'anterior_sha256': feito[1]['sha256']})
        self.assertEqual(justificado[0], 200, justificado[2][:300])
        self.assertEqual(justificado[1]['afirmacoes'][0]['justificativa']['marca']['autor'], 'Edu Editor')
        self.assertRegex(justificado[1]['afirmacoes'][0]['identificador'], r'^AF-alpha-(T\d+-)?01$')  # outros testes da classe já criaram textos em alpha

    def test_o_pacote_do_dossie_baixa_pela_sessao_e_nao_cruza_de_redacao(self):
        """D3: gerar e baixar pelo servidor. Quem lê baixa; o convidado não alcança; a outra redação recebe a recusa de um id que não existe."""
        criado = self.post('reporter', 'redacao-criar', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'titulo': 'Texto do dossiê',
                                                         'texto': 'O valor foi pago em 2021. A obra parou em março.'})
        self.assertEqual(criado[0], 200, criado[2][:300])
        gerado = self.post('reporter', 'dossie-gerar-interno', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': criado[1]['id']})
        self.assertEqual(gerado[0], 200, gerado[2][:300])
        pedido = {'caso': 'alpha', 'id': gerado[1]['id'], 'arquivo': 'pacote'}
        for quem in ('reporter', 'editor', 'leitor', 'dono'):
            baixado = self.post(quem, 'dossie-baixar', pedido)
            self.assertEqual(baixado[0], 200, quem)
            self.assertTrue(baixado[2].startswith(b'PK'), quem)
        self.assertEqual(self.post('convidado', 'dossie-baixar', pedido)[0], 403)
        self.assertEqual(self.post('convidado', 'dossie-geracoes', {'caso': 'alpha'})[0], 403)
        inexistente = self.post('dono_b', 'dossie-baixar', {'caso': 'beta', 'id': 'Z' + 'e' * 32, 'arquivo': 'pacote'})
        de_alfa = self.post('dono_b', 'dossie-baixar', {'caso': 'beta', 'id': gerado[1]['id'], 'arquivo': 'pacote'})
        self.assertEqual((de_alfa[0], de_alfa[2]), (inexistente[0], inexistente[2]))
        self.assertGreaterEqual(de_alfa[0], 400)
        self.sem_sentinela(de_alfa[2])
        self.assertEqual(self.post('reporter', 'dossie-baixar', {**pedido, 'arquivo': '../../segredo'})[0], 400)
        self.assertEqual(self.post('reporter', 'dossie-baixar', {**pedido, 'extra': 1})[0], 400)

    def test_os_recortes_do_dossie_sao_pedidos_sem_nenhuma_trava_e_a_geracao_so_grava_dentro_dela(self):
        """O recorte leva cerca de meio segundo cada, no processo isolado: nem a trava exclusiva nem a compartilhada podem estar presas enquanto ele roda.
        Desde o laço da Viga (rotas_dossie.gerar), o plano dos recortes é feito no dossies.planejar, sob a trava compartilhada, e o recorte no
        dossies.preparar, sem trava nenhuma."""
        from unittest.mock import patch
        import dossies
        criado = self.post('reporter', 'redacao-criar', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'titulo': 'Texto dos recortes',
                                                         'texto': 'O valor foi pago em 2021.'})
        self.assertEqual(criado[0], 200, criado[2][:300])
        estados = []
        trava = self.server.cadastro_lock

        def recortador(pdf, pagina, trecho, **kw):
            estados.append(('recorte', trava.locked(), trava._leitores))
            return {'png': b'\x89PNG', 'achou': True, 'achado': 'trecho', 'retangulo': [0, 0, 1, 1]}

        pedido = {'chave': ('D001', 1, 'x'), 'cache': ('a' * 64, 1, 'x'), 'documento_id': 'D001', 'pagina': 1, 'trecho': 'x', 'caminho': Path('/nao/lido')}

        def planejar(*a, **k):
            estados.append(('planejar', trava.locked(), trava._leitores))
            return [pedido]

        with patch.object(dossies, '_recortador_padrao', return_value=recortador), patch.object(dossies, 'planejar_recortes', side_effect=planejar):
            gerado = self.post('reporter', 'dossie-gerar-interno', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': criado[1]['id']})
        self.assertEqual(gerado[0], 200, gerado[2][:300])
        self.assertEqual(estados, [('planejar', False, 1), ('recorte', False, 0)],
                         'o plano é uma leitura sob a trava compartilhada; o recorte, sem trava nenhuma')

    def test_a_previa_da_nova_versao_e_so_de_quem_grava_versao_nova_pela_sessao(self):
        """Coruja (B1 de 5c29f0d): a prévia faz a conta da reconciliação, então é do dono e do repórter; o editor, o leitor e o convidado recebem 403."""
        criado = self.post('reporter', 'redacao-criar', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'titulo': 'Texto da prévia',
                                                         'texto': 'O valor foi pago em 2021. A obra parou em março.'})
        self.assertEqual(criado[0], 200, criado[2][:300])
        pedido = {'caso': 'alpha', 'id': criado[1]['id'], 'texto': 'O valor foi pago em 2022. A obra parou em março.'}
        antes = self.retrato()
        for quem in ('editor', 'leitor', 'convidado'):
            self.assertEqual(self.post(quem, 'redacao-nova-versao-previa', pedido)[0], 403, quem)
        self.assertEqual(self.retrato(), antes, 'uma recusa mexeu nos dados')
        for quem in ('reporter', 'dono'):
            resposta = self.post(quem, 'redacao-nova-versao-previa', pedido)
            self.assertEqual(resposta[0], 200, (quem, resposta[2][:200]))
            self.assertEqual((resposta[1]['texto_mudou'], len(resposta[1]['reabertas'])), (True, 1), quem)
        self.assertEqual(self.retrato(), antes, 'a prévia gravou alguma coisa')

    def test_a_versao_de_entrega_e_so_do_dono_e_do_editor_pela_sessao_e_nao_cruza_de_redacao(self):
        """D5 (R-DOS-7): quem gera, vê as tarjas e baixa a entrega é o dono ou o editor; o repórter e o leitor não a alcançam, nem a lista."""
        texto = 'O valor foi pago em 2021.'
        criado = self.post('reporter', 'redacao-criar', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'titulo': 'Texto da entrega',
                                                         'texto': texto})
        self.assertEqual(criado[0], 200, criado[2][:300])
        justificado = self.post('editor', 'redacao-justificar', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'id': criado[1]['id'],
                                                                 'anterior_sha256': criado[1]['sha256'], 'afirmacao_id': criado[1]['afirmacoes'][0]['id'],
                                                                 'justificativa': {'tipo': 'fato_notorio', 'motivo': 'Notório.'}})
        self.assertEqual(justificado[0], 200, justificado[2][:300])
        publicado = self.post('reporter', 'publicacao-registrar', {
            'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': criado[1]['id'], 'titulo': 'A obra', 'veiculo': 'Jornal', 'autores': ['Rita'],
            'url': 'https://jornal.example/obra', 'publicado_em': {'data': '2026-11-25', 'hora': '14:30', 'fuso': 'America/Sao_Paulo'}, 'texto': texto})
        self.assertEqual(publicado[0], 200, publicado[2][:300])
        corpo = {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': criado[1]['id'], 'destinatario': 'Marina Costa, advogada'}
        antes = self.retrato()
        for quem in ('reporter', 'leitor', 'convidado'):
            self.assertEqual(self.post(quem, 'dossie-gerar-entrega', corpo)[0], 403, quem)
            self.assertEqual(self.post(quem, 'dossie-tarjas', {'caso': 'alpha', 'texto_id': criado[1]['id']})[0], 403, quem)
            self.assertEqual(self.post(quem, 'dossie-entregas', {'caso': 'alpha', 'texto_id': criado[1]['id']})[0], 403, quem)
            self.assertEqual(self.post(quem, 'dossie-tarja', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': criado[1]['id'],
                                                              'acao': 'marcar', 'termo': 'Fulano'})[0], 403, quem)
        self.assertEqual(self.retrato(), antes, 'uma recusa mexeu nos dados')
        tarjas = self.post('editor', 'dossie-tarjas', {'caso': 'alpha', 'texto_id': criado[1]['id']})
        self.assertEqual(tarjas[0], 200, tarjas[2][:300])
        marcada = self.post('editor', 'dossie-tarja', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': criado[1]['id'], 'acao': 'marcar', 'termo': 'Fulano'})
        self.assertEqual((marcada[0], marcada[1]['por']), (200, 'Edu Editor'), marcada[2][:300])
        gerado = self.post('editor', 'dossie-gerar-entrega', corpo)
        self.assertEqual(gerado[0], 200, gerado[2][:300])
        self.assertEqual((gerado[1]['versao_do_dossie'], gerado[1]['destinatario']), ('entrega', 'Marina Costa, advogada'))
        pedido = {'caso': 'alpha', 'id': gerado[1]['id'], 'arquivo': 'pacote'}
        for quem in ('editor', 'dono'):
            baixado = self.post(quem, 'dossie-baixar-entrega', pedido)
            self.assertEqual(baixado[0], 200, quem)
            self.assertTrue(baixado[2].startswith(b'PK'), quem)
        for quem in ('reporter', 'leitor', 'convidado'):
            self.assertEqual(self.post(quem, 'dossie-baixar-entrega', pedido)[0], 403, quem)
        self.assertEqual(self.post('editor', 'dossie-baixar', pedido)[0], 400, 'a entrega não sai pela porta do interno')
        interno = self.post('reporter', 'dossie-gerar-interno', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': criado[1]['id']})
        self.assertEqual(interno[0], 200, interno[2][:300])
        self.assertEqual(self.post('editor', 'dossie-baixar-entrega', {**pedido, 'id': interno[1]['id']})[0], 400, 'o interno não sai pela porta da entrega')
        visto = self.post('reporter', 'dossie-geracoes', {'caso': 'alpha', 'texto_id': criado[1]['id']})
        self.assertEqual([g['versao_do_dossie'] for g in visto[1]['geracoes']], ['interno'], 'o leitor de geração não vê a entrega nem o destinatário')
        inexistente = self.post('dono_b', 'dossie-baixar-entrega', {'caso': 'beta', 'id': 'Z' + 'e' * 32, 'arquivo': 'pacote'})
        de_alfa = self.post('dono_b', 'dossie-baixar-entrega', {'caso': 'beta', 'id': gerado[1]['id'], 'arquivo': 'pacote'})
        self.assertEqual((de_alfa[0], de_alfa[2]), (inexistente[0], inexistente[2]))
        self.sem_sentinela(de_alfa[2])

    # --- criação, lixeira, suspensão -------------------------------------------------------------

    def test_apuracao_nova_tem_id_do_servidor_e_posse_de_quem_cria(self):
        arquivo = {'nome': 'novo.txt', 'base64': base64.b64encode('Texto sintético novo.\n'.encode('utf-8')).decode('ascii')}
        pedido = {'novo': True, 'titulo': 'Apuração nova sintética', 'aviso_sigilo': 1, 'natureza': 'sinteticos', 'arquivos': [arquivo]}
        posses = lambda: len(acesso.listar_redacoes(self.root)) and sum(r['apuracoes'] for r in acesso.listar_redacoes(self.root))  # noqa: E731
        antes = posses()
        escolhido = self.post('reporter', 'cadastrar', {**pedido, 'caso': 'beta'})
        self.assertEqual((escolhido[0], escolhido[1]['codigo']), (403, 'campos_nao_permitidos'))
        self.assertEqual(self.post('reporter', 'cadastrar', {**pedido, 'caso': 'meu_id'})[2], escolhido[2])  # no oracle
        self.assertEqual(self.post('reporter', 'cadastrar', {'novo': True})[0], 400)  # refused by the route: nothing left
        self.assertEqual(posses(), antes)
        for quem in ('editor', 'leitor', 'convidado'):
            self.assertEqual(self.post(quem, 'cadastrar', pedido)[0], 403, quem)
        conhecidas = {c['id'] for c in self.get('reporter', '/api/catalogo')[1]['casos']}
        status, _, bruto = self.post('reporter', 'cadastrar', pedido)
        self.assertEqual(status, 200, bruto[:300])
        (nova,) = {c['id'] for c in self.get('reporter', '/api/catalogo')[1]['casos']} - conhecidas
        self.assertIn(nova, bruto.decode('utf-8'))  # the receipt names the case the server created
        self.assertRegex(nova, r'^apuracao_[0-9a-f]{32}$')
        registro = acesso.posse(self.root, nova)
        self.assertEqual((registro['organizacao'], registro['responsavel'], registro['origem']), (self.a, self.ids['reporter'], 'mesa'))
        self.assertIn(nova, {c['id'] for c in self.get('reporter', '/api/catalogo')[1]['casos']})
        self.assertIn(nova, {c['id'] for c in self.get('dono', '/api/catalogo')[1]['casos']})
        for quem in ('editor', 'reporter2', 'dono_b'):
            self.assertNotIn(nova, {c['id'] for c in self.get(quem, '/api/catalogo')[1]['casos']}, quem)
            self.assertEqual(self.post(quem, 'analises', {'caso': nova})[0], 404, quem)
        self.assertEqual(self.post('reporter', 'analises', {'caso': nova})[0], 200)

    def test_na_lixeira_posse_e_alcance_continuam_e_quem_nao_alcanca_nao_percebe_nada(self):
        fora = self.post('editor', 'analises', {'caso': INEXISTENTE})
        excluido = self.post('reporter2', 'excluir', {'tipo': 'caso', 'caso': 'delta'})
        self.assertEqual(excluido[0], 200, excluido[2][:200])
        item = excluido[1]['item']['id']
        try:
            self.assertEqual(acesso.posse(self.root, 'delta')['responsavel'], self.ids['reporter2'])
            self.assertIn('delta', self.get('reporter2', '/api/sessao')[1]['conta']['casos'])  # still within reach
            self.assertNotIn('delta', {c['id'] for c in self.get('dono', '/api/catalogo')[1]['casos']})
            for operacao in ('analises', 'apuracao-notas', 'caso-participantes', 'codex-listar', 'rascunhos-listar'):
                with self.subTest(operacao=operacao):
                    dentro = self.post('reporter2', operacao, {'caso': 'delta'})  # reaches it: told it is in the trash
                    self.assertEqual(dentro[0], 400, dentro[2][:200])
                    self.assertIn('lixeira', dentro[1]['erro'])
                    for quem in ('editor', 'reporter', 'dono_b'):  # does not reach it: the answer of always
                        resposta = self.post(quem, operacao, {'caso': 'delta'})
                        self.assertEqual((resposta[0], resposta[2]), (fora[0], fora[2]), quem)
            self.assertIn(item, {i['id'] for i in self.post('dono', 'gerenciar-listar', {})[1]['lixeira']})
            self.assertIn(item, {i['id'] for i in self.post('reporter2', 'gerenciar-listar', {})[1]['lixeira']})
            self.assertNotIn(item, {i['id'] for i in self.post('reporter', 'gerenciar-listar', {})[1]['lixeira']})
            nao_existe = self.post('reporter', 'restaurar', {'item': 'e' * 32})
            self.assertEqual(self.post('reporter', 'restaurar', {'item': item})[2], nao_existe[2])  # a colleague out of the case
            self.assertEqual(self.post('editor', 'restaurar', {'item': item})[0], 403)
        finally:
            self.assertEqual(self.post('reporter2', 'restaurar', {'item': item})[0], 200)  # who answers for it restores
        self.assertEqual(self.post('reporter2', 'analises', {'caso': 'delta'})[0], 200)

    def test_redacao_suspensa_nao_opera_e_a_outra_nem_percebe(self):
        acesso.definir_situacao_redacao(self.root, self.b, 'suspensa')
        try:
            for operacao, dados in (('codex-status', {}), ('analises', {'caso': 'beta'}), ('equipe-listar', {})):
                status, corpo, _ = self.post('dono_b', operacao, dados)
                self.assertEqual((status, corpo.get('codigo')), (403, 'redacao_suspensa'), operacao)
            self.assertEqual(self.get('dono_b', '/api/catalogo')[0], 403)
            # Nor the page, the session or the server's capabilities: nobody of a suspended newsroom operates.
            for caminho in ('/api/sessao', '/api/integracao', '/api/cota', '/api/fila'):
                status, corpo, _ = self.get('reporter_b', caminho)
                self.assertEqual((status, corpo.get('codigo')), (403, 'redacao_suspensa'), caminho)
            status, cabecalhos, pagina = self.pedir('GET', '/', cabecalhos={'Cookie': self.sessoes['dono_b'][0]})
            self.assertEqual((status, cabecalhos['Content-Type']), (403, 'text/html; charset=utf-8'))
            self.assertIn('suspensa', pagina.decode('utf-8'))
            for segredo in (self.sessoes['dono_b'][1], cenario.REDACAO_B, 'Dono Sentinela', 'data-papel'):
                self.assertNotIn(segredo, pagina.decode('utf-8'))  # a plain notice: no token, no name, no application
            acesso.limpar_limites()
            descartavel = self._entrar('rep.sentinela')  # signing in still works, and so does signing out
            self.assertEqual(self.post(descartavel, 'sessao-sair', {})[0], 200)
            self.assertEqual(self.get('dono', '/api/sessao')[0], 200)  # the other newsroom goes on
            self.assertEqual(self.pedir('GET', '/', cabecalhos={'Cookie': self.sessoes['dono'][0]})[0], 200)
            self.assertEqual(self.post('dono', 'analises', {'caso': 'alpha'})[0], 200)
            self.assertEqual(self.post('dono', 'analises', {'caso': 'beta'})[2], self.post('dono', 'analises', {'caso': INEXISTENTE})[2])
        finally:
            acesso.definir_situacao_redacao(self.root, self.b, 'ativa')
        self.assertEqual(self.post('dono_b', 'analises', {'caso': 'beta'})[0], 200)
        self.assertEqual((self.get('dono_b', '/api/sessao')[0], self.get('dono_b', '/api/integracao')[0]), (200, 200))

    def test_configuracao_do_servidor_nao_vai_com_caminhos(self):
        status, corpo, bruto = self.post('dono', 'ambiente', {})
        self.assertEqual(status, 200)
        self.assertNotIn('python', corpo)
        self.assertNotIn(str(self.root), bruto.decode('utf-8'))

    def test_ferramenta_em_curso_nao_vai_ao_ambiente_de_nenhuma_redacao(self):
        """As chamadas de ferramenta ainda em curso (conversa e há quantos segundos) são de quem opera a Mesa, que no
        serviço hospedado as lê no registro do servidor: aqui toda redação alcança ``ambiente``."""
        import time
        da_beta, da_alfa = self.conversas['equipe', 'beta'], self.conversas['equipe', 'alpha']
        for chave in ((cenario.CASO_B, da_beta), ('alpha', da_alfa)):
            self.manager.ferramentas[chave] = [time.monotonic() - 90]
            self.addCleanup(self.manager.ferramentas.pop, chave, None)
        self.assertEqual({f['conversa'] for f in self.manager.ferramentas_em_curso()}, {da_beta, da_alfa})
        for quem in ('dono', 'reporter', 'dono_b', 'reporter_b'):
            status, corpo, bruto = self.post(quem, 'ambiente', {})
            self.assertEqual(status, 200, quem)
            self.assertNotIn('ferramentas_em_curso', corpo, quem)
            for conversa in (da_beta, da_alfa):  # not even the own newsroom's: nobody here restarts the Mesa
                self.assertNotIn(conversa, bruto.decode('utf-8'), quem)
        # The second lock, alone: the gate drops it even if a route put it there.
        cheia = {'pronto': True, 'python': 'C:/x/python.exe', 'ferramentas_em_curso': [{'conversa': da_beta, 'segundos': 90}]}
        self.assertEqual(autorizacao.filtrar(self.root, 'piloto', {'papel': 'dono', 'casos': ()}, 'ambiente', cheia),
                         {'pronto': True})

    # --- invariantes -----------------------------------------------------------------------------

    def test_fora_do_modo_local_ninguem_tem_todas_as_apuracoes(self):
        for quem in self.sessoes:
            sid = self.sessoes[quem][0].split('=', 1)[1]
            principal = acesso.sessao(self.root, sid)
            self.assertIsInstance(principal['casos'], list, quem)
            self.assertIsNotNone(principal['organizacao'], quem)
            self.assertLessEqual(set(principal['responsavel_de']), set(principal['casos']), quem)
        principal = acesso.sessao(self.root, self.sessoes['dono'][0].split('=', 1)[1])
        for defeituoso in ({**principal, 'casos': None}, {**principal, 'papel': 'admin'}, {**principal, 'conta': None}):
            with self.assertRaises(autorizacao.Recusa) as recusa:  # a principal like this is a defect: it does not pass
                autorizacao.conferir(self.root, 'piloto', defeituoso, 'analises', {'caso': 'alpha'})
            self.assertEqual(recusa.exception.status, 503)

    def test_se_o_portao_falhar_a_segunda_conferencia_ainda_recusa(self):
        with self.assertRaisesRegex(ValueError, 'não liberada'):
            interface_pesquisa.executar(self.root, 'analises', {'caso': 'beta'}, casos=['alpha'])
        with self.assertRaisesRegex(ValueError, 'não liberada'):
            interface_pesquisa.executar(self.root, 'apuracao-notas', {'caso': 'beta'}, casos=['alpha', 'gama'])
        with self.assertRaises(ValueError):
            self.manager.eventos(self.conversas['equipe', 'beta'], casos=['alpha'])

    def test_operacao_que_nao_esta_na_matriz_nao_existe(self):
        self.assertEqual(self.post('dono', 'acesso-listar', {})[0], 404)
        self.assertEqual(self.post('dono', 'contas-listar', {})[0], 404)  # withdrawn with the invitation (P30)
        with self.assertRaises(autorizacao.Recusa) as recusa:
            autorizacao.conferir(self.root, 'piloto', acesso.sessao(self.root, self.sessoes['dono'][0].split('=', 1)[1]),
                                 'operacao-nova-sem-linha', {})
        self.assertEqual(recusa.exception.status, 404)


class RotasNaoLeemOPapelTest(unittest.TestCase):
    """Static check: the routes ask the gate; they never decide by the role of who calls."""

    LEITURA_DO_PAPEL = re.compile(r"""(principal|conta|sessao)\s*(\[\s*['"]papel['"]\s*\]|\.get\(\s*['"]papel['"])""")

    def test_nenhum_modulo_de_rota_le_o_papel_de_quem_chama(self):
        arquivos = [*sorted(SCRIPTS.glob('rotas_*.py')), SCRIPTS / 'interface_pesquisa.py']
        self.assertGreaterEqual(len(arquivos), 12)
        for arquivo in arquivos:
            for numero, linha in enumerate(arquivo.read_text(encoding='utf-8').splitlines(), 1):
                self.assertIsNone(self.LEITURA_DO_PAPEL.search(linha), f'{arquivo.name}:{numero}: {linha.strip()}')

    def test_o_local_e_o_unico_modo_em_que_casos_pode_ser_nenhum(self):
        fonte = (SCRIPTS / 'rotas_contas.py').read_text(encoding='utf-8')
        self.assertEqual(fonte.count("'casos': None"), 1)  # the single operator of the local mode
        local = {'papel': 'dono', 'conta': None, 'casos': None, 'organizacao': None}
        concedido = autorizacao.conferir(Path('.'), 'local', local, 'analises', {'caso': 'qualquer'})
        self.assertEqual((concedido.caso, concedido.restrito, concedido.dono), ('qualquer', False, None))
        for operacao in ('caso-participantes', 'conta-ver', 'conta-senha-trocar', 'equipe-listar',
                         'equipe-remover'):  # accounts, newsrooms and teams do not exist in the local mode
            with self.assertRaises(autorizacao.Recusa):
                autorizacao.conferir(Path('.'), 'local', local, operacao, {})


if __name__ == '__main__':
    unittest.main()
