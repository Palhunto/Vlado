"""As recusas da síntese dizem o que falhou e o que valeria, e saem juntas.

Na prova paga, a publicação da síntese foi recusada de 4 a 5 vezes por rodada com "Referência do briefing sem destino
correspondente.", sem dizer qual referência nem quais valiam: cada recusa é uma chamada inteira com o contexto todo. A
recusa agora nomeia todas as marcas, o motivo de cada uma e as que valem; o mesmo para as recusas vizinhas que o modelo
pode corrigir. Só IDs, versões e nomes de destino: nada de caminho interno nem de texto de documento.

Agente sintético e provedor simulado; sem rede e sem modelo.
"""
import json
import re
import unittest

import test_codex_integracao as fixture
import test_fluxo_codex as fluxo
import test_fora_do_briefing as fora
from agente_fluxo_fixture import decisao_da_rodada
from comum import sha256
from fixture_achados import Ambiente
from registros_achados import LIMITE_NA_RECUSA, publicar, validar

INDEVIDOS = ('saidas', 'execucoes', '.md', 'A fonte declara', 'A fonte sintética')


class MensagensDoValidadorTest(unittest.TestCase):
    """O validador da publicação (o mesmo do agente de chat) sobre uma síntese montada à mão."""

    def setUp(self):
        self.fx = Ambiente()
        self.addCleanup(self.fx.cleanup)
        self.root = self.fx.root
        inicial = self.fx.dados()
        primeira = publicar(self.root, 'alpha', 'R001', inicial)
        self.anterior = inicial
        self.dados = self.fx.sucessora(inicial, primeira, 'r2')
        self.fx.revisar(self.dados)
        self.fx.briefing(self.dados)

    def texto(self, conteudo):
        artefato = next(a for a in self.dados['artefatos'] if a['tipo'] == 'briefing')
        caminho = self.fx.run() / artefato['arquivo']
        caminho.write_text(conteudo, encoding='utf-8')
        artefato['sha256'] = sha256(caminho)

    def recusa(self):
        with self.assertRaises(ValueError) as erro:
            validar(self.root, 'alpha', 'R001', self.dados, self.anterior)
        mensagem = str(erro.exception)
        for trecho in INDEVIDOS:
            self.assertNotIn(trecho, mensagem)
        return mensagem

    def test_a_sintese_de_partida_e_aceita(self):
        self.assertEqual(validar(self.root, 'alpha', 'R001', self.dados, self.anterior)['estado'], 'valido')

    def test_todas_as_marcas_sem_destino_com_o_motivo_e_as_que_valem(self):
        self.dados['destinos'].append({'achado_id': 'A002', 'versao': 1, 'destino': 'pendencia', 'motivo': 'Sem suporte.',
                                       'briefing': None, 'revisao_suporte': None})
        self.texto('[A001@v2] valor. [A001@v1] antigo. [A002@v1] pendente. [A999@v1] inventado. [A001@v1] de novo.\n')
        mensagem = self.recusa()
        self.assertIn('Referência do briefing sem destino correspondente.', mensagem)
        self.assertIn('[A001@v1] (o destino incluido de A001 é o da v2: escreva [A001@v2])', mensagem)
        self.assertIn('[A002@v1] (A002 está como pendencia)', mensagem)
        self.assertIn('[A999@v1] (A999 não é achado deste conjunto)', mensagem)
        self.assertIn('Marcas que valem (destino incluido neste briefing): [A001@v2].', mensagem)
        self.assertEqual(mensagem.count('[A001@v1] ('), 1)  # a repeated mark is named once
        self.assertNotIn('ID/versão ausente', mensagem)

    def test_incluido_sem_a_marca_e_marca_errada_saem_na_mesma_recusa(self):
        self.texto('[A001@v1, A001@v2] valor.\n[A001@v1] antigo.\n')
        mensagem = self.recusa()
        self.assertIn('ID/versão ausente do briefing: o texto não traz a marca de achado com destino incluido: [A001@v2].', mensagem)
        self.assertIn('uma por colchete', mensagem)
        self.assertIn('[A001@v1] (o destino incluido de A001', mensagem)

    def test_a_lista_longa_e_cortada_e_contada(self):
        self.texto('[A001@v2] valor.\n' + ' '.join(f'[A{n:03}@v1]' for n in range(100, 100 + LIMITE_NA_RECUSA + 5)))
        mensagem = self.recusa()
        self.assertEqual(len(re.findall(r'\[A1\d\d@v1\] \(', mensagem)), LIMITE_NA_RECUSA)
        self.assertIn(' e mais 5.', mensagem)

    def test_destino_orfao_diz_qual_e_as_versoes_atuais(self):
        self.dados['destinos'].append({'achado_id': 'A001', 'versao': 7, 'destino': 'pendencia', 'motivo': 'x',
                                       'briefing': None, 'revisao_suporte': None})
        self.assertIn('Destino editorial órfão: A001 v7 não é achado e versão deste conjunto. '
                      'Achados e versões atuais: A001 v2, A002 v1.', self.recusa())

    def test_inclusao_sem_suporte_diz_qual_o_motivo_e_quem_pode(self):
        self.dados['destinos'][-1]['revisao_suporte'] = 1  # the review of v1, 'parcial'
        mensagem = self.recusa()
        self.assertIn('Inclusão exige redação sustentada e briefing identificado: A001 v2 '
                      '(revisao_suporte não aponta uma revisão sustentado dessa versão).', mensagem)
        self.assertIn('Achados cuja versão atual tem a última revisão sustentado: A001 v2.', mensagem)
        self.dados['destinos'][-1]['revisao_suporte'] = 2
        self.dados['revisoes_assistidas'].pop()
        mensagem = self.recusa()
        self.assertIn('A001 v2 (a última revisão dessa versão não é sustentado)', mensagem)
        self.assertIn('última revisão sustentado: nenhum.', mensagem)

    def test_suporte_que_mudou_diz_qual(self):
        self.dados['revisoes_assistidas'].append({**self.dados['revisoes_assistidas'][-1], 'suporte': 'parcial'})
        mensagem = self.recusa()
        self.assertIn('Suporte mudou: acrescentar retirada/substituição do destino antes de publicar: A001 v2 não tem mais', mensagem)

    def test_fora_da_lista_diz_todos(self):
        self.dados['destinos'][-1]['destino'] = 'fora_do_briefing'
        self.texto('Texto principal sem marca.\n\nOutros achados sustentados\n- nada\n')
        self.assertIn('Achado fora do briefing ausente da lista "Outros achados sustentados" do briefing: falta escrever na '
                      'lista, por extenso, A001 v2.', self.recusa())


class RecusaDaSinteseNoFluxoTest(unittest.TestCase):
    """O que o modelo recebe ao guardar a síntese na Mesa, e se só com a recusa dá para corrigir na chamada seguinte."""

    start = fixture.CodexIntegrationTest.start
    setUp = fluxo.FluxoAutomaticoTest.setUp
    tool, wait_stage, end, step, terminal = (getattr(fluxo.FluxoAutomaticoTest, n) for n in
                                             ('tool', 'wait_stage', 'end', 'step', 'terminal'))
    evidencia, ate_a_sintese = fora.ForaDoBriefingTest.evidencia, fora.ForaDoBriefingTest.ate_a_sintese

    def entrega(self, texto, *destinos):
        return json.dumps({'texto': texto, 'destinos': [{'achado_id': a, 'destino': d, 'motivo': 'Sintético.'} for a, d in destinos],
                           **decisao_da_rodada(self.ctx_atual()['meta'].get('instrucoes'))}, ensure_ascii=False)

    def ctx_atual(self):
        return self.manager.contexts[self.identifier]

    def pelo_modelo(self, entrega):
        """The call as the agent's server makes it: the answer is the tool result the model reads."""
        antes = len(self.manager.rpc.sent)
        self.manager._request(self.identifier, {'id': 'sintese-sintetica', 'method': 'item/tool/call', 'params': {
            'tool': 'consultar_acervo', 'arguments': {'acao': 'guardar', 'etapa': 'sintese', 'texto': entrega}}})
        resposta = self.manager.rpc.sent[antes:][-1]['result']
        return resposta['success'], resposta['contentItems'][0]['text']

    def test_uma_recusa_traz_tudo_e_basta_para_a_chamada_seguinte_publicar(self):
        self.ate_a_sintese(suporte_a002='parcial')
        pipeline = self.ctx_atual()['pipeline']
        inventada = 'f' * 64
        errada = ('Resposta sintética.\n[A001@v9] A fonte sintética declara valor 123.\n'
                  f'[A002@v1] A fonte sintética traz uma marcação de script. [fonte:{inventada}]\n'
                  'O repasse foi de 900 mil.\n')
        destinos = (('A001', 'incluido'), ('A002', 'pendencia'))
        aceito, mensagem = self.pelo_modelo(self.entrega(errada, *destinos))
        self.assertFalse(aceito)
        for trecho in (f'referência sem leitura registrada nesta rodada: [fonte:{inventada[:16]}...]',
                       'Incluído sem citação de sua evidência de suporte na síntese: A001 v1 (evidências de suporte: E001)',
                       'a marca de achado com destino incluido: [A001@v1].',
                       '[A001@v9] (o destino incluido de A001 é o da v1: escreva [A001@v1])',
                       '[A002@v1] (A002 está como pendencia)',
                       'Marcas que valem (destino incluido neste briefing): [A001@v1].',
                       'Conferência do briefing contra os achados', '"900 mil"'):
            self.assertIn(trecho, mensagem)
        self.assertEqual(mensagem.count(f'[fonte:{inventada[:16]}...]'), 1)  # named once, not again by the briefing check
        for trecho in ('saidas/', 'execucoes', str(self.root)):
            self.assertNotIn(trecho, mensagem)
        self.assertEqual(sorted(p.name for p in (self.ctx_atual()['run'] / 'saidas/achados/revisoes').iterdir()),
                         ['r1_busca', 'r2_revisao'])
        # The correction uses only what the message says (the mark to write, the evidence to cite, what to drop).
        escrever = re.search(r'escreva (\[A001@v\d+\])', mensagem)[1]
        evidencia = re.search(r'A001 v1 \(evidências de suporte: (E\d{3})', mensagem)[1]
        certa = (f'Resposta sintética.\n{escrever} A fonte sintética declara valor 123. [fonte:{pipeline.evidence_refs[evidencia]}]\n'
                 # The pending finding is cited by its source alone, as the refusal says.
                 f'Fica pendente a marcação de script. [fonte:{pipeline.evidence_refs["E002"]}]\n')
        aceito, resposta = self.pelo_modelo(self.entrega(certa, *destinos))
        self.assertTrue(aceito, resposta)
        self.end()
        self.terminal()
        self.assertEqual(self.ctx['meta']['estado'], 'concluido', self.ctx['meta'].get('situacao'))

    def test_todos_os_achados_com_o_mesmo_erro_saem_numa_recusa_so(self):
        self.ate_a_sintese()
        ref = self.refs['hit']['referencia']
        texto = (f'Resposta sintética.\n[A001@v1] A fonte sintética declara valor 123. [fonte:{ref}]\n'
                 f'[A002@v1] A fonte sintética traz uma marcação de script. [fonte:{ref}]\n')
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'fora_do_briefing'), ('A002', 'fora_do_briefing')))
        self.assertFalse(aceito)
        self.assertIn('A001 v1, A002 v1 está fora do briefing: liste sem a marca [A001@v1], [A002@v1]', mensagem)
        self.assertIn('A001 v1, A002 v1 está fora do briefing: depois do texto principal, abra a seção', mensagem)
        self.assertIn('Marcas que valem (destino incluido neste briefing): nenhum.', mensagem)
        aceito, mensagem = self.pelo_modelo(self.entrega(
            'Resposta sintética.\n\n## Outros achados sustentados\n- nada por extenso\n',
            ('A001', 'fora_do_briefing'), ('A002', 'fora_do_briefing')))
        self.assertFalse(aceito)
        self.assertIn('pelo ID e versão por extenso: A001 v1, A002 v1.', mensagem)
        self.assertIn('sem a citação [fonte:...] da sua evidência de suporte na seção "Outros achados sustentados": '
                      'A001 v1 (evidências de suporte: E001), A002 v1 (evidências de suporte: E002).', mensagem)
        self.manager.cancelar(self.identifier)
        self.terminal()

    def test_o_nao_sustentado_diz_qual_e_quem_pode_e_o_destino_que_falta_diz_os_achados(self):
        self.ate_a_sintese(suporte_a002='parcial')
        ref = self.refs['hit']['referencia']
        texto = (f'[A001@v1] A fonte sintética declara valor 123. [fonte:{ref}]\n'
                 f'[A002@v1] A fonte sintética traz uma marcação de script. [fonte:{ref}]\n')
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'incluido')))
        self.assertFalse(aceito)
        self.assertIn('Inclua exatamente um destino para cada achado: A001, A002.', mensagem)
        aceito, mensagem = self.pelo_modelo(self.entrega(texto, ('A001', 'incluido'), ('A002', 'incluido')))
        self.assertFalse(aceito)
        self.assertIn('A síntese só pode incluir a redação com última revisão sustentado (também na lista fora do briefing): '
                      'A002 v1 (parcial, destino incluido). Achados cuja versão atual tem a última revisão sustentado: A001 v1;',
                      mensagem)
        self.assertNotIn('Referência do briefing', mensagem)  # the mark of a destination already refused is not refused twice
        self.manager.cancelar(self.identifier)
        self.terminal()


if __name__ == '__main__':
    unittest.main()
