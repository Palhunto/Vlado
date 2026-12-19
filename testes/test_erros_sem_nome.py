"""Respostas de erro sem o nome de documento de fonte protegida (P56; Leva 2 do Maestro, 18/12/2026).

(1) e (2), a observação da Tranca: as respostas de ERRO não passavam pela troca da fonte protegida. Com o original de um
documento protegido fora do disco, o preparar-pdfs (dono e repórter) e o inventário (leitor e editor, que não são donos)
respondiam «Arquivo ausente: casos/.../originais/D002_<nome guardado>.pdf». Pelo caminho real, em HTTP, no modo piloto com
contas sintéticas.

(3), a nota da Tranca: a recusa da síntese mostra a redação do achado cortada em 157 caracteres (conferencia_briefing._resumo),
e o corte partia o nome de um documento que a troca da tela não acha pela metade. Pelo fluxo da Mesa, com o agente sintético:
a recusa vai ao modelo e, no fim da tentativa, ao aviso que a tela lê.

Sem modelo e sem rede.
"""
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import unittest
from unittest import mock
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apuracao  # noqa: E402
import cadastrar_documentos as cadastro  # noqa: E402
from comum import ler_json  # noqa: E402
import conferencia_briefing  # noqa: E402
import fila_extracao  # noqa: E402
import fonte_protegida  # noqa: E402
import interface_pesquisa  # noqa: E402
import origens  # noqa: E402
from test_autorizacao import Http  # noqa: E402
import test_codex_integracao as integracao  # noqa: E402  (módulos, para não recoletar os TestCases deles)
from test_fila_extracao import gravador  # noqa: E402
import test_fluxo_codex as fluxo  # noqa: E402
import test_fora_do_briefing as fora  # noqa: E402
import test_recusas_sintese as recusas  # noqa: E402

RECEBIDO = 'Relato de Zefa Fonte.pdf'  # o nome com que o arquivo chegou: leva à fonte
CONTA = {'id': 'conta-sintetica', 'nome': 'Conta Sintética'}


@unittest.skipUnless(importlib.util.find_spec('pypdf'), 'Extrator PDF necessário')
class ErroSemNomeHttpTest(Http):
    def setUp(self):
        super().setUp()
        from test_extracao_cadastro_pdf import pdf_sintetico
        envio = self.root / 'envio'
        envio.mkdir()
        cadastro.cadastrar(self.root, 'alpha', [pdf_sintetico(envio / RECEBIDO, ['Relato sintetico.'])], natureza='sinteticos')
        self.doc = next(d for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos']
                        if d.get('nome_recebido') == RECEBIDO)
        self.guardado = Path(self.doc['arquivo']).name  # D002_Relato_de_Zefa_Fonte.pdf: o nome do arquivo na pasta de originais
        self.assertIn('Zefa', self.guardado)
        self.conta('Rui', 'rui', papel='reporter', casos=['alpha'])
        self.conta('Leo', 'leo', papel='leitor', casos=['alpha'])
        self.conta('Eva', 'eva', papel='editor', casos=['alpha'])
        self.pedidos = (('dono', self.admin, 'preparar-pdfs'), ('reporter', self.entrar('rui'), 'preparar-pdfs'),
                        ('leitor', self.entrar('leo'), 'inventario'), ('editor', self.entrar('eva'), 'inventario'))
        original = self.root / self.doc['arquivo']
        self.bytes_do_original = original.read_bytes()
        os.chmod(original, stat.S_IWRITE)
        original.unlink()  # o original sumiu do disco: a conferência do acervo recusa citando o arquivo

    def proteger(self):
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x',
                                      'documento_id': self.doc['id'], 'documento_sha256': self.doc['sha256'],
                                      'tipo': 'fonte_protegida'}, CONTA)
        self.assertIn(self.doc['id'], fonte_protegida.protegidos(self.root, 'alpha'))

    def sem_nome(self, corpo, onde):
        texto = json.dumps(corpo, ensure_ascii=False)
        self.assertNotIn(self.guardado, texto, f'{onde}: o nome do arquivo guardado apareceu')
        self.assertNotIn('Zefa', texto, f'{onde}: um pedaço do nome apareceu')

    def test_o_erro_do_preparar_pdfs_e_do_inventario_nao_cita_o_nome_do_protegido(self):
        # Controle: antes da proteção, o erro de quem lê a apuração cita o arquivo, como de qualquer documento.
        status, corpo = self.post(self.pedidos[2][1], 'inventario', {'caso': 'alpha'})
        self.assertEqual(status, 400, corpo)
        self.assertIn(self.guardado, corpo['erro'])
        self.proteger()
        for papel, sessao, operacao in self.pedidos:
            with self.subTest(papel=papel, operacao=operacao):
                status, corpo = self.post(sessao, operacao, {'caso': 'alpha'})
                self.assertEqual(status, 400, corpo)
                self.sem_nome(corpo, f'{papel} em {operacao}')
                # A mensagem da rota continua a dela, com o documento pelo id (a troca põe o id no lugar do nome do arquivo).
                self.assertTrue(corpo['erro'].startswith('Arquivo ausente: casos/alpha/'), corpo)
                self.assertIn(f'/originais/{self.doc["id"]}', corpo['erro'])

    def test_o_motivo_do_lote_na_falha_fechada_da_fila_nao_cita_o_nome(self):
        """A publicação que acha o acervo mudado e um original fora do disco recusa o lote citando o arquivo guardado
        (comum.conferir_arquivo), e a fila guarda esse motivo por 24 h. Com o manifesto ilegível, a troca da fila falha fechado:
        o motivo saía cru para quem alcança a apuração."""
        (self.root / self.doc['arquivo']).write_bytes(self.bytes_do_original)  # a recepção confere o acervo: o original no lugar
        self.proteger()
        recusa = ValueError(f'Arquivo ausente: {self.doc["arquivo"]}')  # a frase de conferir_arquivo, na publicação
        with mock.patch.object(fila_extracao, 'publicar_lote', side_effect=recusa):
            lote = self.server.fila.receber('alpha', gravador(('anexo.txt', b'Anexo sintetico.\n')), natureza='sinteticos')
            with self.assertRaisesRegex(ValueError, 'Arquivo ausente'):
                self.server.fila.aguardar(lote, 60)
        com_o_id = f'Arquivo ausente: {Path(self.doc["arquivo"]).parent.as_posix()}/{self.doc["id"]}'
        leitor = self.pedidos[2][1]
        status, _, bruto = self.get(leitor, '/api/fila?lote=' + lote)
        self.assertEqual(status, 200, bruto)
        self.assertEqual(json.loads(bruto)['lote']['motivo'], com_o_id)  # controle: legível, a troca da fila já põe o id
        (self.root / 'casos/alpha/manifesto.json').write_text('{"documentos": [', encoding='utf-8')
        for consulta in ('lote=' + lote, ''):
            with self.subTest(consulta=consulta):
                status, _, bruto = self.get(leitor, '/api/fila?' + consulta)
                self.assertEqual(status, 200, bruto)
                corpo = json.loads(bruto)
                self.sem_nome(corpo, f'fila com {consulta or "todos os lotes"}')
                nosso = corpo['lote'] if 'lote' in corpo else next(item for item in corpo['lotes'] if item['lote'] == lote)
                self.assertEqual((nosso['estado'], nosso['recibo'], nosso['motivo']), ('falha', None, com_o_id))

    def test_a_troca_que_falha_responde_a_frase_fixa(self):
        self.proteger()
        with mock.patch.object(interface_pesquisa.fonte_protegida, 'ocultar', side_effect=OSError('troca')):
            status, corpo = self.post(self.pedidos[2][1], 'inventario', {'caso': 'alpha'})
        self.assertEqual(status, 400, corpo)
        self.sem_nome(corpo, 'troca que falhou')
        self.assertTrue(corpo['erro'].startswith(interface_pesquisa.FALHA_INTERNA), corpo)


    def test_os_conflitos_de_rascunho_e_de_nota_passam_pela_troca(self):
        """409 com o que está guardado (lacuna da Tranca no e30ea2be). O rascunho em conflito volta com o texto salvo, que
        pode citar o nome. A nota volta hoje só com id, revisão e data: o teste forja um atual com o nome e guarda o
        contrato, que toda resposta de erro passa pela troca."""
        self.proteger()
        rotulo = fonte_protegida.rotulo(self.doc['id'])
        rascunho = {'caso': 'alpha', 'tela': 'pergunta', 'versao': 0, 'conteudo': {'texto': f'Ver o {RECEBIDO}.'}}
        status, corpo = self.post(self.admin, 'rascunhos-salvar', rascunho)
        self.assertEqual(status, 200, corpo)
        status, corpo = self.post(self.admin, 'rascunhos-salvar', {**rascunho, 'conteudo': {'texto': 'Outra aba.'}})
        self.assertEqual(status, 409, corpo)
        self.sem_nome(corpo, 'conflito de rascunho')
        self.assertEqual(corpo['atual']['conteudo']['texto'], f'Ver o {rotulo}.')
        conflito = apuracao.ConflitoNota({'nota_id': 'E1', 'revisao': 2, 'titulo': f'Sobre o {RECEBIDO}'})
        with mock.patch.object(apuracao, 'executar', side_effect=conflito):
            status, corpo = self.post(self.admin, 'apuracao-nota-salvar', {'caso': 'alpha', 'nota_id': 'E1', 'revisao_nota': 1})
        self.assertEqual(status, 409, corpo)
        self.sem_nome(corpo, 'conflito de nota')
        self.assertEqual(corpo['atual']['titulo'], f'Sobre o {rotulo}')

    def test_o_caso_que_o_portao_resolve_pela_conversa_vale_para_a_troca(self):
        """Pedido só com a conversa (lacuna da Tranca no e30ea2be): a troca usa a apuração que o portão resolveu, porque o
        pedido não a traz."""
        (self.root / self.doc['arquivo']).write_bytes(self.bytes_do_original)  # a rodada confere o acervo ao começar
        conversa = self.perguntar(self.admin)
        self.proteger()
        recusa = ValueError(f'Arquivo ausente: {self.doc["arquivo"]}')
        with mock.patch.object(self.manager, 'cancelar', side_effect=recusa):
            status, corpo = self.post(self.admin, 'codex-cancelar', {'conversa': conversa})
        self.assertEqual(status, 400, corpo)
        self.sem_nome(corpo, 'pedido só com a conversa')
        self.assertIn(f'/originais/{self.doc["id"]}', corpo['erro'])


class ResumoTest(unittest.TestCase):
    """O resumo da recusa da síntese (conferencia_briefing._resumo), sem rodada."""

    def test_junta_os_espacos_antes_da_troca(self):
        # N1 da Tranca no 9388de81: trocado antes de juntar, o nome escrito com quebra de linha, tab ou dois espaços no meio
        # não era achado, e a junção o devolvia inteiro.
        rotulo = fonte_protegida.rotulo('D002')
        troca = fonte_protegida.Trocador.__new__(fonte_protegida.Trocador)
        troca.protegidos, troca.pares = frozenset({'D002'}), (('Relato de Zefa Fonte.txt', rotulo),)
        for escrito in ('Relato de\nZefa Fonte.txt', 'Relato de\tZefa Fonte.txt', 'Relato de  Zefa Fonte.txt'):
            with self.subTest(escrito=escrito):
                resumo = conferencia_briefing._resumo(f'A fonte sintética cita o {escrito} no fim.', troca)
                self.assertEqual(resumo, f'A fonte sintética cita o {rotulo} no fim.')

    def test_o_corte_volta_ate_nenhum_nome_ficar_partido(self):
        # O laço do corte (lacuna da Tranca no 9388de81): ao recuar para o começo de um nome, o corte pode cair dentro de
        # outro que termina depois. Numa passada só, ficaria «Ana Maria», pedaço do nome «Ana Maria Zefa».
        texto = 'a' * 139 + ' Ana Maria Zefa Fonte no fim.'
        # 157 cai dentro de «Zefa Fonte» (150 a 160), depois do fim de «Ana Maria Zefa» (140 a 154).
        self.assertEqual((texto.index('Ana Maria Zefa'), texto.index('Zefa Fonte')), (140, 150))
        self.assertEqual(conferencia_briefing._resumo(texto, None, ('Ana Maria Zefa', 'Zefa Fonte')), 'a' * 139 + ' ...')


class RedacaoCortadaTest(unittest.TestCase):
    """(3): a redação de A001 cita duas vezes o arquivo de D002, e o corte de 157 cai dentro da segunda. Na 1ª tentativa
    da síntese, D002 ainda não é protegido (a proteção vem depois, e a troca da tela tem de achar o que ficou guardado);
    na 2ª, já é (a troca vem antes do corte, e o modelo não lê o nome)."""
    start = integracao.CodexIntegrationTest.start
    setUp = fluxo.FluxoAutomaticoTest.setUp
    tool, wait_stage, end, step, terminal = (getattr(fluxo.FluxoAutomaticoTest, n)
                                             for n in ('tool', 'wait_stage', 'end', 'step', 'terminal'))
    evidencia = fora.ForaDoBriefingTest.evidencia
    entrega, ctx_atual, pelo_modelo = (getattr(recusas.RecusaDaSinteseNoFluxoTest, n)
                                       for n in ('entrega', 'ctx_atual', 'pelo_modelo'))

    def percorrer(self, nome):
        """A rodada até o fim da síntese recusada duas vezes; o que o modelo leu em cada tentativa."""
        envio = self.root / 'envio'
        envio.mkdir()
        (envio / nome).write_text('Relato sintetico.\n', encoding='utf-8')
        cadastro.cadastrar(self.root, 'alpha', [envio / nome], natureza='sinteticos')
        doc = next(d for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos'] if d.get('nome_recebido') == nome)
        redacao = (f'A fonte sintética declara valor 123 no arquivo {nome}, recebido pela equipe da redação; o mesmo '
                   f'valor volta no arquivo {nome} na página final.')
        self.assertEqual(' '.join(redacao.split())[:157].rsplit('arquivo ', 1)[1], 'Relato de Zefa Fonte',
                         'o corte de 157 cai dentro do segundo nome')
        for etapa in ('inventario', 'plano', 'busca'):
            self.step(etapa)
        self.step('geracao_inicial', {'texto': 'Geração inicial sintética.', 'achados': [
            {'subquestao': 'Qual valor a fonte declara?', 'redacao': redacao, 'natureza': 'alegacao_atribuida',
             'limitacoes': 'Sintético.', 'evidencias': [self.evidencia(fora.LINHA_VALOR)]},
            {'subquestao': 'O que mais a fonte traz?', 'redacao': 'A fonte sintética traz uma marcação de script.',
             'natureza': 'declaracao_documental', 'limitacoes': 'Sintético.', 'evidencias': [self.evidencia(fora.LINHA_SCRIPT)]}]})
        self.wait_stage('revisao')
        self.tool({'acao': 'ler', 'referencia': self.refs['hit']['referencia']})
        self.step('revisao', {'texto': 'Revisão sintética pela mesma IA.', 'revisoes': [
            {'achado_id': 'A001', 'suporte': 'sustentado', 'motivo': 'Literal.', 'limitacoes': 'Sintético.', 'acao': 'manter'},
            {'achado_id': 'A002', 'suporte': 'parcial', 'motivo': 'Literal.', 'limitacoes': 'Sintético.', 'acao': 'pendencia'}]})
        exagero = self.entrega('Resposta sintética.\n[A001@v1] A fonte sintética sempre declara valor 123. '
                               f'[fonte:{self.refs["hit"]["referencia"]}]\n', ('A001', 'incluido'), ('A002', 'pendencia'))
        lidas = []
        for tentativa in (1, 2):
            self.wait_stage('sintese', tentativa)
            if tentativa == 2:
                origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x',
                                              'documento_id': doc['id'], 'documento_sha256': doc['sha256'],
                                              'tipo': 'fonte_protegida'}, CONTA)
            aceito, lida = self.pelo_modelo(exagero)
            self.assertFalse(aceito)
            self.assertIn('"sempre" é mais forte que A001 v1', lida)  # Q2: a recusa mostra a redação de A001
            lidas.append(lida)
            self.end()
        self.terminal()
        return doc, lidas

    def tela(self):
        """Os eventos da conversa como a tela os lê (Conversas.eventos, que passa pela troca), todas as páginas."""
        eventos, cursor = [], 0
        while True:
            pagina = self.manager.eventos(self.identifier, after=cursor)
            if not pagina['eventos']:
                return eventos
            eventos += pagina['eventos']
            cursor = pagina['cursor']

    def conferir(self, nome):
        doc, (primeira, segunda) = self.percorrer(nome)
        rotulo = f'Documento de fonte protegida {doc["id"]}'

        def partidos(texto, inteiro):
            return [inteiro[:k] + '...' for k in range(4, len(inteiro)) if inteiro[:k] + '...' in texto]

        with self.subTest('1ª tentativa, D002 ainda sem proteção: o nome pode ir inteiro ao modelo, nunca partido'):
            self.assertFalse(partidos(primeira, ' '.join(nome.split())), primeira)
        with self.subTest('2ª, D002 protegido: o modelo lê o rótulo, nem o nome nem pedaço dele, e o rótulo inteiro'):
            self.assertNotIn('Zefa', segunda)
            self.assertIn(rotulo, segunda)
            self.assertFalse(partidos(segunda, rotulo), segunda)
        with self.subTest('a tela, depois da proteção: nem o nome nem pedaço dele'):
            # Dois avisos por tentativa (a falha da ferramenta e o fim da tentativa) trazem a recusa. Os da 1ª foram gravados
            # antes da proteção: a troca da leitura acha o nome inteiro.
            avisos = [texto for texto in (json.dumps(e, ensure_ascii=False) for e in self.tela() if e['tipo'] == 'aviso')
                      if 'é mais forte que A001 v1' in texto]
            self.assertEqual(len(avisos), 4, avisos)
            self.assertTrue(any('Nova tentativa automática' in a for a in avisos), avisos)
            for aviso in avisos:
                self.assertNotIn('Zefa', aviso)
                self.assertIn(rotulo, aviso)

    def test_nome_partido_pelo_corte(self):
        self.conferir('Relato de Zefa Fonte.txt')

    def test_nome_com_espacos_juntados_pelo_resumo(self):
        # O resumo põe a frase numa linha só e junta os espaços: «Relato de  Zefa» fica «Relato de Zefa».
        self.conferir('Relato de  Zefa Fonte.txt')


if __name__ == '__main__':
    unittest.main()
