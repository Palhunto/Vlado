"""Dossiê de verificação, D5: a versão de entrega, as tarjas e as regras de fonte protegida (R-DOS-7, R-DOS-11).

A entrega vai a quem não é da redação: exige o destinatário, a publicação registrada e nenhuma afirmação publicada sem suporte e sem justificativa;
sai tarjada (CPF, telefone, e-mail e endereço com CEP sozinhos; o resto o editor marca e desfaz com motivo), sem imagem do original, sem os arquivos
originais (a menos que o editor mande) e, para fonte protegida, sem hash, órgão e data de recebimento. Sem modelo e sem rede.
"""
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import unittest
import uuid
import zipfile

from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caderno
import conferencia_redacao as redacao
import dossie
import dossie_entrega
import dossie_tarjas
import dossies
import origens
import rotas_dossie
from test_dossie import Base, CONTA, QUANDO, TEXTO
from test_dossie_pdf import limpo, texto_do_pdf

AGORA = datetime(2026, 11, 29, 15, 0, 0, tzinfo=timezone.utc)
EDITORA = {'id': 'conta-eda', 'nome': 'Eda Editora'}
MOTIVO_COM_DADOS = 'Informado por Mariana Souza (fulana@exemplo.com.br, CPF 529.982.247-25).'


class TarjasTest(unittest.TestCase):
    def achados(self, texto):
        return [(texto[i:f], tipo) for i, f, tipo in dossie_tarjas._achados(texto)]

    def test_cpf_formatado_ou_so_digitos_validos(self):
        self.assertEqual(self.achados('CPF 529.982.247-25 e 52998224725.'), [('529.982.247-25', 'cpf'), ('52998224725', 'cpf')])
        self.assertEqual(self.achados('Número 12345678901 e 11111111111, processo 20240012345.'), [], 'dígitos sem dígito verificador não são CPF')

    def test_telefone_so_no_formato_que_nao_se_confunde_com_ano_ou_valor(self):
        for texto in ('(11) 98765-4321', '11 98765-4321', '+55 11 98765-4321', '98765-4321', '(11) 3333-4444'):
            with self.subTest(texto=texto):
                self.assertEqual([t for _, t in self.achados(texto)], ['telefone'])
        self.assertEqual(self.achados('Entre 2021-2022 foram R$ 3.333-4444 e o processo 12 2021-2022.'), [])

    def test_email_e_endereco_com_cep(self):
        self.assertEqual(self.achados('Escreva a Ana.Souza@exemplo.com.br.'), [('Ana.Souza@exemplo.com.br', 'email')])
        self.assertEqual(self.achados('Mora na Rua das Flores, 123, Centro, 01310-100 São Paulo.'),
                         [('Rua das Flores, 123, Centro, 01310-100', 'endereco')])
        self.assertEqual(self.achados('CEP 01310-100.'), [('CEP 01310-100', 'endereco')])
        self.assertEqual(self.achados('A rua das Flores é bonita.'), [], 'endereço sem CEP não sai sozinho: é o editor quem marca')

    def test_cpf_com_espacos_telefone_fixo_celular_em_digitos_e_cep_com_rotulo(self):
        """Coruja (R1 do D5): o que o primeiro conjunto de padrões perdia."""
        self.assertEqual(self.achados('CPF 529 982 247 25.'), [('529 982 247 25', 'cpf')])
        for telefone in ('11 3333-4444', '11987654321', '+55 11 98765-4321', '5511987654321'):
            with self.subTest(telefone=telefone):
                self.assertEqual(self.achados(f'Ligue {telefone}.'), [(telefone, 'telefone')])
        self.assertEqual(self.achados('CEP 01310100.'), [('CEP 01310100', 'endereco')])
        self.assertEqual(self.achados('CEP: 01310-100.'), [('CEP: 01310-100', 'endereco')])

    def test_numero_de_processo_valor_e_ano_nao_viram_tarja(self):
        for texto in ('processo 546810/2021', 'R$ 1.533,33', 'entre 2021-2022', 'processo 12 2021-2022', 'protocolo 1234567890', 'número 20240012345',
                      'CNPJ 12.345.678/0001-95', 'foram 123 456 789 01 itens', 'ligação 20 3333-4444', 'R$ 98.765.432,10', 'lote 01310100'):
            with self.subTest(texto=texto):
                self.assertEqual(self.achados(texto), [], texto)

    def test_a_chave_do_cpf_e_do_telefone_ignora_a_formatacao_e_a_do_email_a_caixa(self):
        self.assertEqual(dossie_tarjas.chave_de('cpf', '529.982.247-25'), dossie_tarjas.chave_de('cpf', '52998224725'))
        self.assertEqual(dossie_tarjas.chave_de('email', 'A@B.com'), dossie_tarjas.chave_de('email', 'a@b.COM'))
        self.assertNotEqual(dossie_tarjas.chave_de('cpf', '52998224725'), dossie_tarjas.chave_de('telefone', '52998224725'))

    def test_aplicar_tarja_todo_o_texto_menos_hashes_e_nao_muda_o_modelo_de_entrada(self):
        modelo = {'a': 'Fale com fulano@x.com.br', 'sha256': 'x@y.com', 'hash_do_original': '52998224725', 'l': ['CPF 529.982.247-25', {'t': 'Tel (11) 98765-4321'}],
                  'afirmacoes': [], 'cabecalho': {}, 'anexos': {}}
        saida, anexo = dossie_tarjas.aplicar(modelo, [])
        self.assertEqual(saida['a'], 'Fale com [tarja: e-mail]')
        self.assertEqual(saida['l'], ['CPF [tarja: CPF]', {'t': 'Tel [tarja: telefone]'}])
        self.assertEqual((saida['sha256'], saida['hash_do_original']), ('x@y.com', '52998224725'), 'hashes não são varridos')
        self.assertEqual(modelo['a'], 'Fale com fulano@x.com.br')
        self.assertEqual(anexo['por_tipo'], {'e-mail': 1, 'CPF': 1, 'telefone': 1})
        self.assertEqual(anexo['total_de_ocorrencias'], 3)
        self.assertNotIn('fulano', json.dumps(anexo), 'o anexo E nunca traz o que foi tarjado')

    def test_o_termo_do_editor_e_tarjado_sem_diferenciar_caixa_nem_espacos_e_o_automatico_revertido_volta(self):
        modelo = {'a': 'Fulana de Tal falou. FULANA  DE   TAL negou. Contato: fulana@x.com.br', 'afirmacoes': [], 'cabecalho': {}, 'anexos': {}}
        termo = {'origem': 'editor', 'tipo': 'editor', 'termo': 'fulana de tal', 'situacao': 'tarjada', 'motivo': None,
                 'chave': dossie_tarjas.chave_de('editor', 'fulana de tal')}
        revertida = {'origem': 'automatica', 'tipo': 'email', 'termo': None, 'situacao': 'revertida', 'motivo': 'E-mail institucional público.',
                     'chave': dossie_tarjas.chave_de('email', 'fulana@x.com.br'), 'por': 'Eda Editora', 'em_utc': '2026-11-29T15:00:00+00:00'}
        saida, anexo = dossie_tarjas.aplicar(modelo, [termo, revertida])
        self.assertEqual(saida['a'], '[tarja: marcada pelo editor] falou. [tarja: marcada pelo editor] negou. Contato: fulana@x.com.br')
        self.assertEqual(anexo['por_tipo'], {'marcada pelo editor': 2})
        self.assertEqual([(r['tipo'], r['motivo'], r['revertida_por']) for r in anexo['revertidas']], [('email', 'E-mail institucional público.', 'Eda Editora')])

    @staticmethod
    def editor(*termos):
        return [{'origem': 'editor', 'tipo': 'editor', 'termo': t, 'situacao': 'tarjada', 'motivo': None, 'chave': dossie_tarjas.chave_de('editor', t)}
                for t in termos]

    def tarjar(self, textos, *termos):
        """Os ``textos`` numa afirmação de um modelo mínimo, tarjados com os ``termos`` do editor: ``(textos tarjados, anexo E)``."""
        modelo = {'afirmacoes': [{'identificador': 'AF-sintetico-1', 'textos': list(textos)}], 'cabecalho': {}, 'anexos': {}}
        saida, anexo = dossie_tarjas.aplicar(modelo, self.editor(*termos))
        return saida['afirmacoes'][0]['textos'], anexo

    def test_o_termo_do_editor_casa_com_o_nome_escrito_de_outro_modo(self):
        """C5 da segunda passada da Tranca, com os casos da sonda dela (nomes fictícios): antes, cinco destes saíam com o nome, e nada avisava."""
        import unicodedata
        nome = 'João Exemplo Fictício'
        casos = {'igual': (nome, nome), 'maiúsculas': (nome, nome.upper()), 'espaços e quebra de linha': (nome, 'João  Exemplo\nFictício'),
                 'espaço que não quebra': (nome, 'João\u00a0Exemplo Fictício'), 'acentos decompostos (NFD)': (nome, unicodedata.normalize('NFD', nome)),
                 'hífen na quebra de linha': (nome, 'João Exem-\nplo Fictício'), 'quebra de linha sem hífen': (nome, 'João Exem\nplo Fictício'),
                 'hífen invisível': (nome, 'João Exem\u00adplo Fictício'), 'espaço de largura zero': (nome, 'João\u200b Exemplo Fictício'),
                 'ligadura fi do PDF': ('Josefina Exemplo', 'Jose\ufb01na Exemplo'), 'o termo com acento decomposto': (unicodedata.normalize('NFD', nome), nome)}
        # NFKC além da diferença de caixa: letras de largura total (fonte asiática no PDF), que o casefold sozinho não iguala (a ligadura fi ele iguala)
        casos['letras de largura total'] = (nome, ''.join(chr(ord(c) + 0xFEE0) if c.isascii() and c.isalpha() else c for c in nome))
        for caso, (termo, escrito) in casos.items():
            with self.subTest(caso):
                textos, anexo = self.tarjar([f'Segundo {escrito}, o contrato foi assinado.'], termo)
                self.assertEqual(textos, ['Segundo [tarja: marcada pelo editor], o contrato foi assinado.'])
                self.assertEqual(anexo['por_tipo'], {'marcada pelo editor': 1})

    def test_o_termo_curto_nao_casa_atravessando_palavras(self):
        """N1 da Coruja no c0af8f62: com qualquer espaço dentro da palavra, «Ana» tarjava 6 trechos em cinco frases («para [tarja]ção inteir[tarja]
        sem[tarja]»). Dentro da palavra, o espaço só vale junto da quebra de linha."""
        textos = ['A ministra Ana falou cedo.', 'O plano para nação inteira não saiu.', 'Uma\tnação\u00a0nasce assim.', 'Segundo A-\nna, o prazo venceu.',
                  'Depois An\na confirmou.', 'Ninguém viu a nau.']
        tarjados, anexo = self.tarjar(textos, 'Ana')
        rotulo = '[tarja: marcada pelo editor]'
        self.assertEqual(tarjados, [f'A ministra {rotulo} falou cedo.', textos[1], textos[2], f'Segundo {rotulo}, o prazo venceu.',
                                    f'Depois {rotulo} confirmou.', textos[5]])
        self.assertEqual(anexo['por_tipo'], {'marcada pelo editor': 3})

    def test_o_texto_fora_do_termo_sai_byte_a_byte_como_estava(self):
        """A forma normalizada serve só para achar: o que não é o termo não muda (nem a forma decomposta, nem os invisíveis)."""
        import unicodedata
        textos = [unicodedata.normalize('NFD', 'Ação de improbidade na secretaria'), '\ufb01scalização\u200b do contrato', 'Exem-\nplo de outra coisa',
                  unicodedata.normalize('NFD', 'Antes, João Exemplo Fictício; depois, a ação.')]
        tarjados, _ = self.tarjar(textos, 'João Exemplo Fictício')
        self.assertEqual(tarjados[:3], textos[:3])
        self.assertEqual(tarjados[3], unicodedata.normalize('NFD', 'Antes, ') + '[tarja: marcada pelo editor]' + unicodedata.normalize('NFD', '; depois, a ação.'))
        # «ß» vira «ss» sem a diferença de caixa: a forma de busca fica mais longa que o texto, e o trecho tarjado ainda é o do nome
        tarjados, _ = self.tarjar(['Na Straße Nova, João Exemplo Fictício falou.'], 'João Exemplo Fictício')
        self.assertEqual(tarjados, ['Na Straße Nova, [tarja: marcada pelo editor] falou.'])

    def test_um_termo_nao_casa_no_rotulo_de_outra_tarja_e_o_mais_longo_cobre_o_contido(self):
        """Os termos são achados todos no texto de entrada: «editor» não tarja o rótulo «[tarja: marcada pelo editor]», e «Ana Lima» cobre o «Lima»
        de dentro dele, que não conta de novo."""
        textos, anexo = self.tarjar(['Ana Lima falou com o editor. Lima confirmou.'], 'Lima', 'editor', 'Ana Lima')
        self.assertEqual(textos, ['[tarja: marcada pelo editor] falou com o [tarja: marcada pelo editor]. [tarja: marcada pelo editor] confirmou.'])
        self.assertEqual(anexo['por_tipo'], {'marcada pelo editor': 3})

    def test_ocorrencias_de_cada_termo_do_editor_contam_cada_um_por_si_e_zero_quando_nao_aparece(self):
        modelo = {'afirmacoes': [{'identificador': 'AF-1', 'texto': 'Ana Lima falou. Lima confirmou.', 'sha256': 'Lima Lima'}],
                  'cabecalho': {'t': 'JOSE\ufb01NA'}, 'anexos': {}}
        termos = ('Lima', 'Ana Lima', 'Josefina', 'Beltrano Sicrano')
        contagem = dossie_tarjas.ocorrencias_do_editor(modelo, self.editor(*termos))
        self.assertEqual([contagem[dossie_tarjas.chave_de('editor', t)] for t in termos], [2, 1, 1, 0], 'hashes e caminhos não contam')


class Entrega(Base):
    def setUp(self):
        super().setUp()
        # A terceira afirmação não tem documento: o editor a justifica (com dados pessoais no motivo, que a entrega tarja), senão ela bloqueia.
        self.record = redacao.justificar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                              afirmacao_id=self.record['estado']['afirmacoes'][2]['id'],
                                                              justificativa={'tipo': 'fato_notorio', 'motivo': MOTIVO_COM_DADOS}), CONTA)

    def entrega(self, **extra):
        return dossies.gerar_entrega(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id'],
                                                 'destinatario': 'Marina Costa, advogada', **extra}, CONTA, AGORA)

    def zip_da(self, g, versao='entrega'):
        conteudo = dossies.arquivo(self.root, 'alpha', g['id'], 'pacote', versao)[0]
        return zipfile.ZipFile(io.BytesIO(conteudo))


class LiberacaoTest(Entrega):
    def test_sem_publicacao_registrada_a_entrega_nao_sai_e_nada_e_gravado(self):
        with self.assertRaisesRegex(ValueError, 'Registre a publicação'):
            self.entrega()
        self.assertEqual(list((self.root / 'casos/alpha').glob('dossies/Z*')), [])

    def test_afirmacao_publicada_sem_suporte_e_sem_justificativa_bloqueia_com_o_identificador(self):
        self.publicar()
        modelo = dossie.montar(self.root, 'alpha', self.record['id'])
        liberada = [a for a in modelo['afirmacoes'] if a['bloqueia_a_entrega']]
        self.assertEqual(liberada, [], 'o setUp justificou a terceira')
        # outro texto, sem justificar nada: o resumo e a geração dizem o mesmo
        outro = self.criar('A obra custou muito. A obra parou em abril.')
        publicacao_ = __import__('publicacao').registrar(self.root, self.base(texto_id=outro['id'], titulo='Outra', veiculo='Jornal', autores=['Rita'],
                                                                              url='https://jornal.example/outra', publicado_em=QUANDO,
                                                                              texto='A obra custou muito. A obra parou em abril.'), CONTA)
        self.assertTrue(publicacao_['id'])
        resumo = dossie.resumo(self.root, 'alpha', outro['id'])['textos'][0]
        self.assertFalse(resumo['entrega_liberada'])
        with self.assertRaisesRegex(ValueError, r'sem suporte documental e sem justificativa: AF-\S+'):
            dossies.gerar_entrega(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': outro['id'], 'destinatario': 'X Y'}, CONTA, AGORA)

    def test_o_destinatario_e_obrigatorio_e_os_campos_sao_os_da_lista(self):
        self.publicar()
        for extra, trecho in (({'destinatario': ''}, 'Para quem vai'), ({'destinatario': None}, 'Para quem vai'), ({'destinatario': 'x' * 201}, 'Para quem vai'),
                              ({'incluir_originais': 'sim'}, 'Incluir os originais'), ({'hash_de_fonte_protegida': 'AF-alpha-01'}, 'identificadores'),
                              ({'hash_de_fonte_protegida': ['x']}, 'identificadores'), ({'extra': 1}, 'Campos inválidos')):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, trecho):
                self.entrega(**extra)


class ResumoDaEntregaTest(Base):
    """B1 da Coruja: a tela da entrega mostra exatamente o que sai. Os trechos das listas da entrega (o bloqueio e a fonte protegida) vêm tarjados pela mesma
    função do PDF; o CPF e o nome que o editor marcou não aparecem no resumo de entrega."""
    TEXTO = 'Fulana de Tal (CPF 529.982.247-25) recebeu o contrato. Ligue para Fulana de Tal, e-mail fulana@exemplo.com.br.'
    DADOS = ('529.982.247-25', '52998224725', 'fulana@exemplo.com.br', 'Fulana de Tal')

    def setUp(self):
        super().setUp()
        self.outro = self.criar(self.TEXTO, titulo='Com dados')
        self.outro = self.vincular(self.outro, 0, [self.link(self.ia('E001'))])   # a 1ª se apoia em D001; a 2ª não tem suporte
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': doc['documento_id'], 'documento_sha256': doc['sha256'],
                                      'tipo': 'fonte_protegida'}, CONTA)
        rotas_dossie.executar(self.root, 'dossie-tarja', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': self.outro['id'], 'acao': 'marcar', 'termo': 'Fulana de Tal'}, EDITORA)
        __import__('publicacao').registrar(self.root, self.base(texto_id=self.outro['id'], titulo='Com dados', veiculo='Jornal', autores=['Rita'], url='https://jornal.example/dados',
                                                                publicado_em=QUANDO, texto=self.TEXTO), CONTA)

    def resumo(self):
        return dossie.resumo(self.root, 'alpha', self.outro['id'])['textos'][0]

    def test_as_listas_da_entrega_nao_trazem_o_cpf_nem_o_nome_marcado_nem_o_trecho_cru(self):
        r = self.resumo()
        self.assertEqual([i['identificador'] for i in r['bloqueios_da_entrega']], ['AF-alpha-T2-02'], 'a 2ª bloqueia a entrega: sem suporte e sem justificativa')
        self.assertEqual([a['identificador'] for a in r['apoiadas_em_fonte_protegida']], ['AF-alpha-T2-01'])
        for nome in ('bloqueios_da_entrega', 'apoiadas_em_fonte_protegida'):
            with self.subTest(lista=nome):
                texto = json.dumps(r[nome], ensure_ascii=False)
                for dado in self.DADOS:
                    self.assertNotIn(dado, texto, dado)
                self.assertTrue(all('trecho' not in item and item['trecho_na_entrega'] for item in r[nome]), 'só o trecho da entrega, nunca o cru')
        self.assertIn('[tarja: CPF]', r['apoiadas_em_fonte_protegida'][0]['trecho_na_entrega'])
        self.assertIn('[tarja: marcada pelo editor]', r['apoiadas_em_fonte_protegida'][0]['trecho_na_entrega'])
        self.assertIn('[tarja: e-mail]', r['bloqueios_da_entrega'][0]['trecho_na_entrega'])
        # a lista interna continua com o trecho cru (é o texto do repórter e do editor), e cada item traz o da entrega
        self.assertTrue(any('Fulana de Tal' in i['trecho'] for i in r['incompletas']))
        self.assertTrue(all(dado not in i['trecho_na_entrega'] for i in r['incompletas'] for dado in self.DADOS))

    def test_o_texto_da_tela_e_o_do_pdf_da_entrega(self):
        self.outro = redacao.justificar(self.root, self.base(id=self.outro['id'], anterior_sha256=self.outro['sha256'], afirmacao_id=self.outro['estado']['afirmacoes'][1]['id'],
                                                             justificativa={'tipo': 'fato_notorio', 'motivo': 'Fato notório.'}), CONTA)
        r = self.resumo()
        self.assertTrue(r['entrega_liberada'])
        g = dossies.gerar_entrega(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.outro['id'], 'destinatario': 'Marina Costa, advogada'}, CONTA, AGORA)
        pdf = limpo(texto_do_pdf(dossies.arquivo(self.root, 'alpha', g['id'], 'pdf', 'entrega')[0]))
        for item in [*r['incompletas'], *r['apoiadas_em_fonte_protegida']]:
            with self.subTest(item=item['identificador']):
                self.assertIn(limpo(item['trecho_na_entrega']), pdf, 'o que a tela mostra é o que o PDF da mesma entrega traz')
        for dado in self.DADOS:
            self.assertNotIn(limpo(dado), pdf)


class GeracaoDaEntregaTest(Entrega):
    def setUp(self):
        super().setUp()
        self.publicar()

    def test_a_entrega_registra_o_destinatario_a_versao_e_vem_sem_originais_nem_imagem(self):
        g = self.entrega()
        self.assertEqual((g['versao_do_dossie'], g['destinatario'], g['numero'], g['retirada']), ('entrega', 'Marina Costa, advogada', 1, False))
        z = self.zip_da(g)
        self.assertEqual(sorted(z.namelist()), ['COMO_CONFERIR.txt', 'dossie.json', 'dossie.pdf', 'hashes.txt'], 'sem os arquivos originais')
        j = json.loads(z.read('dossie.json'))
        self.assertEqual((j['versao'], j['geracao']['versao'], j['geracao']['destinatario']), ('entrega', 'entrega', 'Marina Costa, advogada'))
        self.assertEqual((j['pacote']['originais_incluidos'], j['pacote']['recortes']), (False, []))
        codigos = [d['codigo'] for d in j['declaracoes_fixas']]
        self.assertIn('tarjas', codigos)
        self.assertIn('sem_originais', codigos)
        ocr = next(d['texto'] for d in j['declaracoes_fixas'] if d['codigo'] == 'ocr')
        self.assertIn('não traz a imagem do original', ocr)
        self.assertEqual(dossie_tarjas.__name__, 'dossie_tarjas')

    def test_as_tarjas_valem_no_json_e_no_pdf_e_o_interno_continua_inteiro(self):
        g = self.entrega()
        z = self.zip_da(g)
        bruto_json, texto_pdf = z.read('dossie.json').decode('utf-8'), texto_do_pdf(z.read('dossie.pdf'))
        for dado in ('fulana@exemplo.com.br', '529.982.247-25', '52998224725'):
            self.assertNotIn(dado, bruto_json)
            self.assertNotIn(limpo(dado), limpo(texto_pdf))
        self.assertIn('[tarja: e-mail]', bruto_json)
        self.assertIn('[tarja: CPF]', bruto_json)
        interno = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA,
                                        recortador=None)
        j_interno = zipfile.ZipFile(io.BytesIO(dossies.arquivo(self.root, 'alpha', interno['id'], 'pacote', 'interno')[0])).read('dossie.json').decode('utf-8')
        self.assertIn('fulana@exemplo.com.br', j_interno)

    def test_o_pdf_diz_para_entrega_para_quem_vai_e_traz_o_anexo_e_sem_o_que_foi_tarjado(self):
        g = self.entrega()
        leitor = PdfReader(io.BytesIO(self.zip_da(g).read('dossie.pdf')))
        texto = '\n'.join(p.extract_text() for p in leitor.pages)
        self.assertIn('Dossiê de verificação · para entrega · versão 1', texto)
        self.assertIn(limpo('Para Marina Costa, advogada'), limpo(texto))
        self.assertIn('Anexo E · Tarjas', texto)
        self.assertIn(limpo('Saem sozinhos só CPF, telefone, e-mail e endereço com CEP'), limpo(texto))
        self.assertIn(limpo('e-mail · automática · 1 ocorrência(s)'), limpo(texto))
        self.assertIn(limpo('Esta versão não traz a imagem do original: o trecho citado está no texto'), limpo(texto))
        self.assertEqual(sum(len(p.images) for p in leitor.pages), 0)
        self.assertNotIn('Anexo E', texto_do_pdf(self.interno_pdf()))

    def interno_pdf(self):
        g = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA,
                                  recortador=None)
        return dossies.arquivo(self.root, 'alpha', g['id'], 'pdf', 'interno')[0]

    def test_o_pedido_de_ajuste_e_a_observacao_da_revisao_ficam_so_no_interno(self):
        j = json.loads(self.zip_da(self.entrega()).read('dossie.json'))
        for a in j['afirmacoes']:
            self.assertIsNone(a['pedido_de_ajuste_aberto'])
            self.assertIsNone(a['quem_decidiu']['observacao'])

    def test_incluir_os_originais_e_decisao_do_editor_e_o_pacote_os_traz(self):
        g = self.entrega(incluir_originais=True)
        z = self.zip_da(g)
        self.assertIn('originais/D001.txt', z.namelist())
        self.assertTrue(json.loads(z.read('dossie.json'))['pacote']['originais_incluidos'])
        self.assertNotIn('sem_originais', [d['codigo'] for d in json.loads(z.read('dossie.json'))['declaracoes_fixas']])

    def test_repetir_sem_mudanca_devolve_a_existente_e_outro_destinatario_gera_outra(self):
        primeira = self.entrega()
        de_novo = self.entrega()
        self.assertEqual(de_novo['id'], primeira['id'])
        outra = self.entrega(destinatario='Outro Destinatário')
        self.assertEqual((outra['numero'], outra['id'] != primeira['id']), (2, True))
        self.assertEqual([g['id'] for g in dossies.listar(self.root, 'alpha', self.record['id'], 'entrega')['geracoes']], [outra['id'], primeira['id']])

    def test_c11_o_id_de_uma_entrega_pedido_como_versao_interna_e_recusado_sem_devolver_a_entrega(self):
        """C11 da segunda passada da Tranca: a versão interna é de quem trabalha na apuração; a entrega e a lista delas, só do dono e do editor.
        Repetir como interna o requisicao_id de uma entrega devolvia o registro dela (para quem vai, hashes, contagens). O contrário também recusa."""
        rid = uuid.uuid4().hex
        entrega = self.entrega(requisicao_id=rid)
        corpo = {'caso': 'alpha', 'requisicao_id': rid, 'autor': 'x', 'texto_id': self.record['id']}
        with self.assertRaisesRegex(ValueError, r'^Identidade de salvamento inválida\.$'):
            dossies.gerar_interno(self.root, corpo, CONTA, AGORA, recortador=None)
        self.assertEqual(dossies.listar(self.root, 'alpha', None, 'interno')['total'], 0)
        self.assertEqual(self.entrega(requisicao_id=rid)['id'], entrega['id'], 'a mesma tentativa de entrega segue devolvendo a entrega')
        interno = dossies.gerar_interno(self.root, {**corpo, 'requisicao_id': uuid.uuid4().hex}, CONTA, AGORA, recortador=None)
        with self.assertRaisesRegex(ValueError, r'^Identidade de salvamento inválida\.$'):
            self.entrega(requisicao_id=interno['id'][1:])
        self.assertEqual(dossies.listar(self.root, 'alpha', None, 'entrega')['total'], 1)

    def test_a_entrega_e_o_interno_ficam_em_listas_e_downloads_separados(self):
        entrega = self.entrega()
        interno = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA,
                                        recortador=None)
        self.assertEqual([g['id'] for g in dossies.listar(self.root, 'alpha', None, 'interno')['geracoes']], [interno['id']])
        self.assertEqual([g['id'] for g in dossies.listar(self.root, 'alpha', None, 'entrega')['geracoes']], [entrega['id']])
        with self.assertRaisesRegex(ValueError, 'não é desta lista'):
            dossies.arquivo(self.root, 'alpha', entrega['id'], 'pacote', 'interno')
        with self.assertRaisesRegex(ValueError, 'não é desta lista'):
            dossies.arquivo(self.root, 'alpha', interno['id'], 'pacote', 'entrega')
        self.assertTrue(dossies.arquivo(self.root, 'alpha', entrega['id'], 'pdf', 'entrega')[0].startswith(b'%PDF'))


class FonteProtegidaTest(Entrega):
    def setUp(self):
        super().setUp()
        self.publicar()
        self.doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                      'documento_sha256': self.doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)

    def protegida(self, j):
        return [e for a in j['afirmacoes'] for e in a['evidencias'] if e.get('disponivel') and e['documento']['rotulo']]

    def test_na_entrega_o_documento_protegido_sai_sem_hash_orgao_recebimento_e_sem_nome(self):
        j = json.loads(self.zip_da(self.entrega()).read('dossie.json'))
        evidencias = self.protegida(j)
        self.assertTrue(evidencias)
        for e in evidencias:
            self.assertEqual((e['hash_do_original'], e['hash_do_derivado'], e['recebido_no_vlado'], e['documento']['orgao_emissor'], e['documento']['nome']),
                             (None, None, None, None, None))
        anexo = next(d for d in j['anexos']['documentos'] if d['documento_id'] == 'D001')
        self.assertEqual((anexo['hash_do_original'], anexo['orgao'], anexo['recebido_no_vlado']), (None, None, None))
        bruto = json.dumps(j, ensure_ascii=False)
        self.assertNotIn(self.doc['sha256'], bruto)
        self.assertNotIn(self.doc['nome_recebido'], bruto)

    def test_o_editor_marca_o_hash_afirmacao_por_afirmacao_e_so_onde_ha_fonte_protegida(self):
        j0 = json.loads(self.zip_da(self.entrega()).read('dossie.json'))
        identificador = next(a['identificador'] for a in j0['afirmacoes'] if any(e.get('disponivel') and e['documento']['rotulo'] for e in a['evidencias']))
        g = self.entrega(hash_de_fonte_protegida=[identificador])
        j = json.loads(self.zip_da(g).read('dossie.json'))
        marcada = next(a for a in j['afirmacoes'] if a['identificador'] == identificador)
        self.assertEqual({e['hash_do_original'] for e in marcada['evidencias'] if e.get('disponivel') and e['documento']['rotulo']}, {self.doc['sha256']})
        self.assertEqual(next(d for d in j['anexos']['documentos'] if d['documento_id'] == 'D001')['hash_do_original'], self.doc['sha256'])
        outra = next(a['identificador'] for a in j['afirmacoes'] if not any(e.get('disponivel') and e['documento']['rotulo'] for e in a['evidencias']))
        with self.assertRaisesRegex(ValueError, 'não citam documento de fonte protegida'):
            self.entrega(hash_de_fonte_protegida=[outra])

    def test_o_original_protegido_nunca_vai_em_pacote_nem_com_incluir_originais(self):
        z = self.zip_da(self.entrega(incluir_originais=True))
        self.assertFalse([n for n in z.namelist() if n.startswith(('originais/D001', 'derivados/D001'))])
        j = json.loads(z.read('dossie.json'))
        self.assertEqual([n['motivo'] for n in j['pacote']['nao_incluidos']], ['fonte_protegida'])

    def test_varredura_dos_bytes_da_entrega_nao_acha_quem_registrou_a_origem_nem_o_hash_do_registro_nem_a_natureza(self):
        """Coruja (B1 do D5): a origem de um documento protegido levaria à fonte (quem registrou, quando, o registro); a entrega só diz o tipo."""
        registrada = origens.COLECAO.listar(self.root, 'alpha')[0]
        self.assertEqual(registrada['historico'][0]['autor'], 'Ana Lima')
        origem = origens.por_documento(self.root, 'alpha')['D001']
        g = self.entrega()
        z = self.zip_da(g)
        partes = {nome: z.read(nome) for nome in z.namelist()}
        partes['dossie.pdf (texto)'] = texto_do_pdf(partes['dossie.pdf']).encode('utf-8')
        j = json.loads(partes['dossie.json'])
        for e in self.protegida(j):
            self.assertEqual(e['origem_do_documento'], {'tipo': 'fonte_protegida', 'rotulo': 'Fonte protegida'})
            self.assertIsNone(e['documento']['natureza_do_documento'])
        anexo = next(d for d in j['anexos']['documentos'] if d['documento_id'] == 'D001')
        self.assertEqual((anexo['origem'], anexo['natureza']), ({'tipo': 'fonte_protegida', 'rotulo': 'Fonte protegida'}, None))
        proibidos = [origem['id'], origem['sha256'], origem['registrada_em_utc'], origem['atualizada_em_utc'], self.doc['sha256'],
                     self.doc['nome_recebido'], 'sinteticos', 'registrada_por', 'atualizada_por']
        for nome, conteudo in partes.items():
            for proibido in proibidos:
                self.assertNotIn(proibido.encode('utf-8'), conteudo, f'{nome} traz {proibido[:24]}')
        self.assertIn(b'Natureza e', partes['dossie.pdf (texto)'].replace(b'\n', b' '))

    def test_o_pdf_da_entrega_diz_omitido_e_nao_traz_o_hash_nem_o_nome(self):
        z = self.zip_da(self.entrega())
        texto = limpo(texto_do_pdf(z.read('dossie.pdf')))
        self.assertIn(limpo('Omitido nesta versão (fonte protegida).'), texto)
        self.assertNotIn(self.doc['sha256'][:16], texto)
        self.assertNotIn(limpo(self.doc['nome_recebido']), texto)


class DecisoesDasTarjasTest(Entrega):
    def setUp(self):
        super().setUp()
        self.publicar()

    def tarja(self, **corpo):
        return rotas_dossie.executar(self.root, 'dossie-tarja', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': self.record['id'], **corpo}, EDITORA)

    def lista(self):
        return rotas_dossie.executar(self.root, 'dossie-tarjas', {'caso': 'alpha', 'texto_id': self.record['id']}, EDITORA)

    def test_a_lista_mostra_as_automaticas_com_onde_aparecem_e_o_aviso(self):
        lista = self.lista()
        tipos = {a['tipo']: a for a in lista['automaticas']}
        self.assertEqual(set(tipos), {'email', 'cpf'})
        self.assertEqual(tipos['email']['exemplo'], 'fulana@exemplo.com.br')
        self.assertTrue(all(a['situacao'] == 'tarjada' and a['ocorrencias'] >= 1 and a['onde'] for a in lista['automaticas']))
        self.assertIn('Saem sozinhos só CPF, telefone, e-mail e endereço com CEP', lista['aviso'])

    def test_o_editor_marca_um_termo_e_ele_sai_tarjado_na_entrega(self):
        marcada = self.tarja(acao='marcar', termo='  Mariana   Souza ')
        self.assertEqual((marcada['origem'], marcada['situacao'], marcada['termo'], marcada['por']), ('editor', 'tarjada', 'Mariana Souza', 'Eda Editora'))
        j = json.loads(self.zip_da(self.entrega()).read('dossie.json'))
        bruto = json.dumps(j, ensure_ascii=False)
        self.assertNotIn('Mariana Souza', bruto)
        self.assertIn('[tarja: marcada pelo editor]', bruto)
        self.assertEqual(j['anexos']['tarjas']['por_tipo'].get('marcada pelo editor'), 1)
        with self.assertRaisesRegex(ValueError, 'já está tarjado'):
            self.tarja(acao='marcar', termo='mariana souza')

    def test_a_lista_diz_quantas_vezes_cada_termo_do_editor_aparece_e_zero_quando_nao_aparece(self):
        """C5: o termo que não aparece no texto não tarja nada; a lista diz 0 e a tela avisa (o nome pode estar escrito de outro modo)."""
        self.tarja(acao='marcar', termo='Mariana Souza')
        self.tarja(acao='marcar', termo='Beltrano Sicrano')
        vezes = {e['termo']: e['ocorrencias'] for e in self.lista()['do_editor']}
        self.assertGreaterEqual(vezes.pop('Mariana Souza'), 1)
        self.assertEqual(vezes, {'Beltrano Sicrano': 0})

    def test_desfazer_uma_automatica_exige_motivo_e_fica_no_anexo_e_ela_pode_voltar(self):
        chave = next(a['chave'] for a in self.lista()['automaticas'] if a['tipo'] == 'email')
        with self.assertRaisesRegex(ValueError, 'motivo'):
            self.tarja(acao='reverter', chave=chave)
        feita = self.tarja(acao='reverter', chave=chave, motivo='E-mail público do órgão.')
        self.assertEqual((feita['origem'], feita['situacao'], feita['motivo']), ('automatica', 'revertida', 'E-mail público do órgão.'))
        j = json.loads(self.zip_da(self.entrega()).read('dossie.json'))
        self.assertIn('fulana@exemplo.com.br', json.dumps(j, ensure_ascii=False), 'revertida: o dado aparece')
        self.assertEqual([(r['tipo'], r['motivo'], r['revertida_por']) for r in j['anexos']['tarjas']['revertidas']], [('email', 'E-mail público do órgão.', 'Eda Editora')])
        self.assertIn('CPF', j['anexos']['tarjas']['por_tipo'])
        with self.assertRaisesRegex(ValueError, 'já foi desfeita'):
            self.tarja(acao='reverter', chave=chave, motivo='De novo.')
        self.tarja(acao='restaurar', chave=chave)
        j2 = json.loads(self.zip_da(self.entrega()).read('dossie.json'))
        self.assertNotIn('fulana@exemplo.com.br', json.dumps(j2, ensure_ascii=False))
        historico = dossie_tarjas.COLECAO.detalhe(self.root, 'alpha', feita['id'])['historico']
        self.assertEqual(len(historico), 2, 'a reversão e a restauração ficam no histórico')

    def test_a_mesma_tentativa_devolve_o_mesmo_resultado_e_a_chave_tem_de_ser_da_lista(self):
        rid = uuid.uuid4().hex
        a = self.tarja(acao='marcar', termo='Mariana Souza', requisicao_id=rid)
        b = self.tarja(acao='marcar', termo='Mariana Souza', requisicao_id=rid)
        self.assertEqual((a['id'], a['sha256']), (b['id'], b['sha256']))
        with self.assertRaisesRegex(ValueError, 'não está na lista'):
            self.tarja(acao='reverter', chave='a' * 64, motivo='x')
        for corpo, trecho in (({'acao': 'marcar', 'termo': 'ab'}, 'Informe o termo'), ({'acao': 'marcar', 'termo': 'x' * 201}, 'Informe o termo'),
                              ({'acao': 'apagar'}, 'Escolha o que fazer'), ({'acao': 'reverter', 'chave': 'nao-e-hash', 'motivo': 'x'}, 'Escolha a tarja'),
                              ({'acao': 'marcar', 'termo': 'Mariana Souza', 'extra': 1}, 'Escolha o que fazer'), ({'acao': 'restaurar', 'chave': 'b' * 64}, 'não está na lista')):
            with self.subTest(corpo=corpo), self.assertRaisesRegex(ValueError, trecho):
                self.tarja(**corpo)

    def test_marcar_ou_desfazer_muda_o_conteudo_e_gera_outra_entrega(self):
        primeira = self.entrega()
        self.tarja(acao='marcar', termo='Mariana Souza')
        segunda = self.entrega()
        self.assertNotEqual(segunda['id'], primeira['id'])
        self.assertEqual(segunda['numero'], 2)

    def test_as_tarjas_de_um_texto_nao_valem_para_outro(self):
        self.tarja(acao='marcar', termo='Mariana Souza')
        outro = self.criar('Segundo fulana, a obra parou.')
        self.assertEqual(dossie_tarjas.decisoes(self.root, 'alpha', outro['id']), [])

    def test_leitura_das_gerações_de_entrega_pela_rota(self):
        self.entrega()
        lista = rotas_dossie.executar(self.root, 'dossie-entregas', {'caso': 'alpha', 'texto_id': self.record['id']}, EDITORA)
        self.assertEqual((lista['total'], lista['geracoes'][0]['versao_do_dossie']), (1, 'entrega'))
        self.assertEqual(rotas_dossie.executar(self.root, 'dossie-geracoes', {'caso': 'alpha', 'texto_id': self.record['id']}, EDITORA)['total'], 0)
        g = rotas_dossie.executar(self.root, 'dossie-gerar-entrega', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': self.record['id'],
                                                                      'destinatario': 'Fulano de Tal'}, EDITORA)
        self.assertEqual((g['versao_do_dossie'], g['destinatario']), ('entrega', 'Fulano de Tal'))


class RetiradaDaEntregaTest(Entrega):
    def test_a_entrega_feita_antes_de_o_documento_virar_protegido_inclui_o_original_e_fica_retirada(self):
        self.publicar()
        g = self.entrega(incluir_originais=True)
        self.assertEqual(g['documentos_expostos'], ['D001'])
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)
        with self.assertRaisesRegex(ValueError, 'passou a ser fonte protegida'):
            dossies.arquivo(self.root, 'alpha', g['id'], 'pacote', 'entrega')
        self.assertTrue(dossies.listar(self.root, 'alpha', None, 'entrega')['geracoes'][0]['retirada'])


class EvidenciaIndisponivelDeFonteProtegidaTest(Entrega):
    """C1 da segunda passada da Tranca, pelo fluxo: D001 é fonte protegida e a cópia congelada dele some da rodada (antivírus, disco,
    restauração parcial). A conferência da rodada para dizendo o caminho do arquivo, que termina no nome com que ele chegou, e as
    evidências da rodada ficam indisponíveis. Nem o JSON nem o PDF das duas versões levam esse nome ou o caminho interno."""

    def setUp(self):
        super().setUp()
        self.publicar()
        do_manifesto = caderno.contexto(self.root, 'alpha')[0]['manifesto']['documentos'][0]
        self.arquivo, self.recebido = Path(do_manifesto['arquivo']).name, do_manifesto['nome_recebido']
        self.assertEqual((do_manifesto['id'], self.arquivo), ('D001', f'D001_{self.recebido}'))

    def proteger(self):
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                      'documento_sha256': doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)

    def tirar_a_copia_congelada(self):
        copias = [p for p in (self.root / 'execucoes' / 'alpha').rglob(self.arquivo) if p.is_file()]
        self.assertTrue(copias)
        for copia in copias:
            copia.unlink()

    def justificar_as_duas(self, motivo='Documento recebido de fonte protegida.'):
        for indice in (0, 1):  # sem evidência disponível, as duas ficam sem suporte: a justificativa de fonte protegida libera a entrega
            self.record = redacao.justificar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                                  afirmacao_id=self.record['estado']['afirmacoes'][indice]['id'],
                                                                  justificativa={'tipo': 'fonte_protegida', 'motivo': motivo}), CONTA)

    def interno(self):
        return dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']},
                                     CONTA, AGORA)

    def arquivos(self, g, versao):
        j = dossies.arquivo(self.root, 'alpha', g['id'], 'json', versao)[0].decode('utf-8')
        return j, limpo(texto_do_pdf(dossies.arquivo(self.root, 'alpha', g['id'], 'pdf', versao)[0]))

    def sem_nome_nem_caminho(self, j, pdf):
        for proibido in (self.arquivo, self.recebido, 'casos/', 'cadastros/', 'entradas/'):
            self.assertNotIn(proibido, j)
            self.assertNotIn(limpo(proibido), pdf)

    def evidencias(self, j):
        return [e for a in json.loads(j)['afirmacoes'] for e in a['evidencias']]

    def test_a_versao_interna_lista_a_evidencia_com_motivo_fechado_e_o_texto_cru_vai_ao_log_sem_o_nome(self):
        self.proteger()
        self.tirar_a_copia_congelada()
        with self.assertLogs('vlado.dossies', 'WARNING') as registro:
            g = self.interno()
        j, pdf = self.arquivos(g, 'interno')
        self.sem_nome_nem_caminho(j, pdf)
        self.assertEqual({(e['documento_id'], e['disponivel'], e['motivo'], e['erro'], e['documento_protegido']) for e in self.evidencias(j)},
                         {('D001', False, 'nao_se_resolve', dossie.INDISPONIVEL['nao_se_resolve'], True)})
        self.assertIn(limpo('Evidência indisponível: ' + dossie.INDISPONIVEL['nao_se_resolve']), pdf)
        self.assertIn(limpo('Documento de fonte protegida D001'), pdf)
        log = '\n'.join(registro.output)
        self.assertIn('Arquivo nao congelado', log)  # quem opera vê o motivo cru, com o nome do arquivo trocado pelo id do documento
        self.assertNotIn(self.recebido, log)

    def test_a_versao_de_entrega_trata_a_evidencia_indisponivel_como_protegida(self):
        self.proteger()
        self.tirar_a_copia_congelada()
        self.justificar_as_duas()
        j, pdf = self.arquivos(self.entrega(), 'entrega')
        self.sem_nome_nem_caminho(j, pdf)
        evidencias = self.evidencias(j)
        self.assertEqual(len(evidencias), 2)
        for e in evidencias:
            self.assertEqual(set(e), set(dossie_entrega.CAMPOS_DA_INDISPONIVEL_PROTEGIDA) | {'motivo', 'erro'})
            self.assertEqual((e['documento_id'], e['motivo'], e['erro']), ('D001', 'fonte_protegida', dossie_entrega.INDISPONIVEL_PROTEGIDA))
        self.assertIn(limpo(dossie_entrega.INDISPONIVEL_PROTEGIDA), pdf)

    def test_o_nome_do_arquivo_escrito_numa_justificativa_sai_trocado_nos_arquivos_do_dossie(self):
        """Em reforço: os arquivos do dossiê passam por ``fonte_protegida.ocultar``, como as respostas do servidor."""
        self.proteger()
        self.tirar_a_copia_congelada()
        self.justificar_as_duas(motivo=f'Chegou como {self.arquivo}, de quem pediu sigilo.')
        for g, versao in ((self.interno(), 'interno'), (self.entrega(), 'entrega')):
            with self.subTest(versao=versao):
                j, pdf = self.arquivos(g, versao)
                self.sem_nome_nem_caminho(j, pdf)
                self.assertIn('Chegou como D001, de quem pediu sigilo.', j)
                self.assertIn(limpo('Chegou como D001, de quem pediu sigilo.'), pdf)

    def test_a_geracao_que_cita_o_documento_so_por_evidencia_indisponivel_e_retirada_quando_ele_vira_protegido(self):
        self.tirar_a_copia_congelada()
        g = self.interno()
        self.assertEqual(g['documentos_expostos'], ['D001'])
        self.proteger()
        with self.assertRaisesRegex(ValueError, 'passou a ser fonte protegida'):
            dossies.arquivo(self.root, 'alpha', g['id'], 'json', 'interno')
        self.assertTrue(dossies.detalhe(self.root, 'alpha', g['id'])['retirada'])

    def test_so_as_frases_fixas_ganham_motivo_proprio_e_qualquer_outro_texto_vira_o_generico(self):
        import evidencias
        import lixeira
        fontes = Path(evidencias.__file__).read_text(encoding='utf-8') + Path(lixeira.__file__).read_text(encoding='utf-8')
        for frase, motivo in dossie._MOTIVO_DA_FRASE.items():
            self.assertIn(frase, fontes)  # a frase ainda é a que esses módulos levantam
            self.assertEqual(dossie.motivo_da_indisponibilidade(frase), motivo)
            self.assertIn(motivo, dossie.INDISPONIVEL)
        for cru in (f'Arquivo nao congelado, ausente ou hash divergente: entradas/casos/alpha/originais/0001/{self.arquivo}',
                    'Fonte/artefato indisponível ou hash divergente: x', '', None, 42):
            self.assertEqual(dossie.motivo_da_indisponibilidade(cru), 'nao_se_resolve')


if __name__ == '__main__':
    unittest.main()
