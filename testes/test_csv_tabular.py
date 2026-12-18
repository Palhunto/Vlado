"""CSV com cópia de trabalho localizada por célula (tarefa csv-teto, item 2, 18/12).

Antes, o CSV ficava sem adaptador no índice: buscar o nome de uma coluna não achava nada, e a única leitura era a ação texto,
linha inteira de centenas de colunas sem dizer de que coluna era cada valor. Agora o cadastro faz, como no XLSX, uma linha por
célula não vazia, ``[L0180 C014 (nome)] valor``, que o índice lê. Só dados sintéticos; sem modelo e sem rede.
"""
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cadastrar_documentos as cadastro
import erros
import extrair_csv
import fila_extracao
import test_fila_extracao as fila_testes
from codex_apuracao import para_o_modelo
from comum import escrever_json, ler_json
from extrair_office import extrair_office
from indice_sqlite import _adaptar, cobertura
from registros_achados import conferir_evidencia
import test_codex_integracao as integracao

ALVO = 'valor_total_atual_sintetico'


def csv_sintetico(linhas=183, colunas=287, delimitador=','):
    """Largo como os de compras públicas; a coluna 14 é ALVO, e o valor da linha 180 é único."""
    saida = io.StringIO()
    escrita = csv.writer(saida, delimiter=delimitador, lineterminator='\n')
    nomes = [f'campo_sintetico_{c:03d}' for c in range(1, colunas + 1)]
    nomes[13] = ALVO
    escrita.writerow(nomes)
    for n in range(2, linhas + 1):
        valores = [f'v{n}x{c}' if c % 3 else '' for c in range(1, colunas + 1)]
        valores[13] = '1583975214.00' if n == 180 else f'{n}000.00'
        escrita.writerow(valores)
    return saida.getvalue()


class ExtrairCsvTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pasta = Path(temp.name)

    def extrair(self, conteudo, nome='tabela.csv'):
        origem = self.pasta / nome
        (origem.write_bytes if isinstance(conteudo, bytes) else lambda t: origem.write_text(t, encoding='utf-8'))(conteudo)
        destino = self.pasta / 'derivado.md'
        destino.unlink(missing_ok=True)
        resultado = extrair_office(origem, 'D005', destino)
        return resultado, (destino.read_text(encoding='utf-8') if destino.exists() else None), origem

    def test_uma_linha_por_celula_com_o_nome_da_coluna(self):
        resultado, texto, origem = self.extrair(csv_sintetico())
        self.assertEqual((resultado['estado'], resultado['formato'], resultado['origem']), ('extraido', 'csv', 'extracao_csv'))
        self.assertEqual((resultado['contagens']['registros'], resultado['contagens']['colunas']), (182, 287))
        linhas = texto.splitlines()
        self.assertIn('## D005 - linha 180', linhas)
        self.assertIn(f'[L0180 C014 ({ALVO})] 1583975214.00', linhas)
        self.assertIn(f'[L0001 C014] {ALVO}', linhas)
        self.assertNotIn('[L0180 C003', texto)  # célula vazia não entra
        self.assertIn('Formato: csv', linhas)
        # O índice lê a cópia: uma unidade por seção, com o localizador em cada linha.
        adaptador, _, unidades = _adaptar(self.pasta / 'derivado.md', 'D005', resultado_sha(origem), 'derivado')
        self.assertEqual(adaptador, 'markdown_csv_v1')
        self.assertEqual(len(unidades), 183)
        self.assertTrue(all(u['estado'] == 'com_texto' for u in unidades))

    def test_ponto_e_virgula_e_valor_com_quebra(self):
        conteudo = 'nome;valor;obs\nalfa;"1.234,56";"linha um\nlinha dois"\nbeta;"9,00";\n'
        resultado, texto, _ = self.extrair(conteudo)
        self.assertEqual(resultado['estado'], 'extraido')
        self.assertIn("Delimitador: ';'", texto)
        self.assertIn('[L0002 C003 (obs)] linha um ⏎ linha dois', texto)
        self.assertIn('[L0003 C002 (valor)] 9,00', texto)
        self.assertTrue(any('quebra de linha dentro de aspas' in a for a in resultado['avisos']))

    def test_mal_formado_fica_pendente_sem_copia(self):
        casos = {'aspas sem fecho': ('a,b\n1,"aberta\n', 'mal_formado'),
                 'nem UTF-8 nem Windows-1252': (b'nome,cidade\nJo\x81o,S\x8fo Paulo\n', 'codificacao'),
                 'byte nulo': (b'a,b\n1,\x002\n', 'mal_formado')}
        for nome, (conteudo, motivo) in casos.items():
            with self.subTest(nome):
                resultado, texto, origem = self.extrair(conteudo)
                self.assertEqual((resultado['estado'], resultado['recusa'], texto), ('erro', motivo, None))
                self.assertIn('original fica preservado', resultado['mensagem'])
                self.assertTrue(origem.exists())

    def test_windows_1252_com_ponto_e_virgula(self):
        # Como os dados abertos brasileiros: Windows-1252, «;», vírgula decimal e acentos (dados sintéticos).
        conteudo = ('ÓRGÃO SUPERIOR;MUNICÍPIO;VALOR LÍQUIDO (R$)\n'
                    'Ministério Sintético;São João;"1.234,56"\n'
                    'Secretaria Fictícia;Açaí do Norte;"9,00"\n').encode('cp1252')
        resultado, texto, _ = self.extrair(conteudo)
        self.assertEqual((resultado['estado'], resultado['codificacao']), ('extraido', 'windows-1252'))
        self.assertIn('Codificacao: windows-1252', texto)
        self.assertIn("Delimitador: ';'", texto)
        self.assertIn('[L0002 C002 (MUNICÍPIO)] São João', texto)
        self.assertIn('[L0003 C003 (VALOR LÍQUIDO (R$))] 9,00', texto)
        self.assertTrue(any('lido como Windows-1252' in a for a in resultado['avisos']))
        utf8, texto_utf8, _ = self.extrair('a;b\nç;1\n')
        self.assertEqual(utf8['codificacao'], 'utf-8')
        self.assertFalse(any('Windows-1252' in a for a in utf8['avisos']))

    def test_tsv_e_tab_com_tabulacao(self):
        for sufixo in ('.tsv', '.tab'):
            with self.subTest(sufixo):
                # Vírgula e ponto e vírgula dentro dos valores: o delimitador é a tabulação, sem detecção.
                resultado, texto, _ = self.extrair('nome\tobs\nalfa\tum, dois; três\n', 'tabela' + sufixo)
                self.assertEqual((resultado['estado'], resultado['formato']), ('extraido', 'csv'))
                self.assertIn("Delimitador: '\\t'", texto)
                self.assertIn('[L0002 C002 (obs)] um, dois; três', texto)

    def test_ponto_e_virgula_com_virgula_decimal_em_toda_linha(self):
        # R1 da Coruja (e146f04e): com tantas vírgulas quanto «;» em toda linha, o Sniffer empatava e ficava com a vírgula.
        sem_cabecalho = 'Cidade 1;1,50;2,75\nCidade 2;3,25;4,00\nCidade 3;5,10;6,90\n'
        resultado, texto, _ = self.extrair(sem_cabecalho)
        self.assertIn("Delimitador: ';'", texto)
        self.assertIn('[L0002 C003 (2,75)] 4,00', texto)
        com_virgula_no_cabecalho = 'municipio;valor pago (R$ 1,00);valor total (R$ 1,00)\nAlfa;1,50;2,75\nBeta;3,25;4,00\n'
        resultado, texto, _ = self.extrair(com_virgula_no_cabecalho)
        self.assertIn('[L0002 C003 (valor total (R$ 1,00))] 2,75', texto)
        self.assertEqual(resultado['contagens']['colunas'], 3)
        so_virgula, texto, _ = self.extrair('a,b,c\n1,2,3\n4,5,6\n')
        self.assertIn("Delimitador: ','", texto)  # arquivo de vírgula segue de vírgula

    def test_acima_do_limite_os_registros_vao_em_blocos(self):
        # R7 (decisão do Maestro): acima de REGISTROS_SEPARADOS, uma seção por bloco, cada célula com o seu localizador.
        # O bloco é de registros inteiros com até LINHAS_POR_BLOCO linhas (barra da Coruja na 06f81313: o tamanho da
        # passagem do índice). Limites reduzidos aqui para não gerar um arquivo de 20 mil registros.
        with mock.patch.object(extrair_csv, 'REGISTROS_SEPARADOS', 5), mock.patch.object(extrair_csv, 'LINHAS_POR_BLOCO', 5):
            resultado, texto, origem = self.extrair('n,valor\n' + ''.join(f'{i},v{i}\n' for i in range(1, 8)))
        linhas = texto.splitlines()
        self.assertEqual([l for l in linhas if l.startswith('## ')],   # 2 linhas por registro: 2 registros (4 linhas) por bloco
                         ['## D005 - cabecalho', '## D005 - linhas 2-3', '## D005 - linhas 4-5', '## D005 - linhas 6-7',
                          '## D005 - linhas 8-8'])
        self.assertIn('[L0006 C002 (valor)] v5', linhas)
        self.assertTrue(any('com até 5 linhas cada' in a for a in resultado['avisos']))
        adaptador, _, unidades = _adaptar(self.pasta / 'derivado.md', 'D005', resultado_sha(origem), 'derivado')
        self.assertEqual((adaptador, [len(u['linhas']) for u in unidades]), ('markdown_csv_v1', [2, 4, 4, 4, 2]))
        self.assertTrue(all(u['estado'] == 'com_texto' for u in unidades))
        # Célula de registro fora do bloco: a fonte inteira em erro, como na seção de um registro só.
        fora = self.pasta / 'fora.md'
        fora.write_text(texto.replace('[L0006 C002 (valor)]', '[L0008 C002 (valor)]'), encoding='utf-8')
        self.assertEqual([u['estado'] for u in _adaptar(fora, 'D005', resultado_sha(origem), 'derivado')[2]], ['erro_leitura'])
        # Registro com mais linhas que o bloco fica sozinho; os curtos seguintes voltam a se juntar.
        with mock.patch.object(extrair_csv, 'REGISTROS_SEPARADOS', 2), mock.patch.object(extrair_csv, 'LINHAS_POR_BLOCO', 3):
            _, texto, _ = self.extrair('a,b,c,d,e\n1,,,,\n2,,,,\n3,3,3,3,3\n4,,,,\n5,,,,\n6,,,,\n7,,,,\n')
        self.assertEqual([l for l in texto.splitlines() if l.startswith('## ')],
                         ['## D005 - cabecalho', '## D005 - linhas 2-3', '## D005 - linhas 4-4', '## D005 - linhas 5-7',
                          '## D005 - linhas 8-8'])
        # Até o limite, uma seção por registro, como antes.
        with mock.patch.object(extrair_csv, 'REGISTROS_SEPARADOS', 7), mock.patch.object(extrair_csv, 'LINHAS_POR_BLOCO', 3):
            _, texto, _ = self.extrair('n,valor\n' + ''.join(f'{i},v{i}\n' for i in range(1, 8)))
        self.assertIn('## D005 - linha 8', texto.splitlines())
        self.assertNotIn('## D005 - linhas', texto)

    def test_teto_duro_de_registros(self):
        with mock.patch.object(extrair_csv, 'LIMITE_REGISTROS', 3):
            resultado, texto, _ = self.extrair('n\n1\n2\n3\n4\n')
        self.assertEqual((resultado['estado'], resultado['recusa'], texto), ('erro', 'limite', None))
        self.assertIn('mais de 3 registros', resultado['mensagem'])

    def test_acima_do_teto_de_celulas_diz_quantas_e_o_que_fazer(self):
        # Decisão do Maestro (18/12): o teto continua o do XLSX; o motivo conta as células e diz o que fazer.
        with mock.patch.object(extrair_csv, 'LIMITE_CELULAS', 5):
            resultado, texto, _ = self.extrair('n,valor\n1,a\n2,b\n3,\n4,d\n')
        self.assertEqual((resultado['estado'], resultado['recusa'], texto), ('erro', 'limite', None))
        frase = ('Tem 9 células preenchidas, acima do limite de 5; envie um recorte com menos colunas ou menos linhas '
                 '(por exemplo, só as colunas da pergunta). O original fica preservado.')
        self.assertEqual((resultado['mensagem'], resultado['mensagem_para_a_tela']), (frase, frase))
        # Com o teto de verdade, a frase tem o código que a tela traduz.
        self.assertEqual(erros.codigo_de('Tem 1234567 células preenchidas, acima do limite de 1 milhão; envie um recorte '
                                         'com menos colunas ou menos linhas (por exemplo, só as colunas da pergunta). '
                                         'O original fica preservado.'), ('csv_celulas', {'celulas': 1234567}))
        self.assertEqual(extrair_csv.LIMITE_CELULAS, 1_000_000)
        # As outras recusas não vão à tela como motivo.
        resultado, _, _ = self.extrair(b'n\x00\n1\n')
        self.assertNotIn('mensagem_para_a_tela', resultado)

    def test_teto_de_bytes(self):
        resultado, texto, _ = self.extrair(csv_sintetico(10, 20))
        self.assertEqual(resultado['estado'], 'extraido')
        origem = self.pasta / 'tabela.csv'
        destino = self.pasta / 'teto.md'
        recusado = extrair_office(origem, 'D005', destino, limite_membro=100)
        self.assertEqual((recusado['estado'], recusado['recusa'], destino.exists()), ('erro', 'limite', False))

    def test_indice_recusa_celula_em_registro_trocado(self):
        _, texto, origem = self.extrair(csv_sintetico(5, 20))
        trocado = self.pasta / 'trocado.md'
        trocado.write_text(texto.replace('[L0004 C001', '[L0003 C001', 1), encoding='utf-8')
        _, _, unidades = _adaptar(trocado, 'D005', resultado_sha(origem), 'derivado')
        self.assertEqual([u['estado'] for u in unidades], ['erro_leitura'])


def resultado_sha(origem):
    from comum import sha256
    return sha256(origem)


class CsvNoAcervoTest(unittest.TestCase):
    setUp = integracao.CodexIntegrationTest.setUp
    start = integracao.CodexIntegrationTest.start
    tool = integracao.CodexIntegrationTest.tool

    def cadastrar(self, nome='contratos_sinteticos.csv'):
        pasta = self.root / 'recebidos_csv'
        pasta.mkdir(exist_ok=True)
        (pasta / nome).write_text(csv_sintetico(), encoding='utf-8')
        recibo = cadastro.cadastrar(self.root, 'alpha', [pasta / nome], natureza='sinteticos')
        manifesto = ler_json(self.root / 'casos/alpha/manifesto.json')
        return recibo, next(d for d in manifesto['documentos'] if d['arquivo'].endswith('.csv'))

    def test_busca_pelo_nome_da_coluna_leva_a_celula(self):
        recibo, documento = self.cadastrar()
        self.assertEqual(documento['extracao_office']['estado'], 'extraido')
        self.assertEqual([d['tipo'] for d in documento['derivados']], ['texto_extraido_csv'])
        self.assertEqual(recibo['extracao_office_resumo']['csv'], 1)
        identificador = self.start()
        achado = self.tool(identificador, 'buscar', consulta=f'"{ALVO}" 1583975214.00', documentos=[documento['id']])
        hit = achado['resultados'][0]
        self.assertEqual(hit['formato'], 'csv')
        self.assertIn(f'L0180 C014 ({ALVO})', hit['localizadores_com_termo'])
        lido = self.tool(identificador, 'ler', referencia=hit['referencia'])
        celula = next(i for i in lido['unidade_completa'] if i['texto'].endswith('1583975214.00'))
        self.assertEqual(celula['localizador'], f'L0180 C014 ({ALVO})')
        self.assertTrue(all(i['localizador'].startswith('L0180 ') for i in lido['unidade_completa']))
        # Ao modelo (rodada da Mesa), sem o que o ler dizia duas vezes (decisão 3 do Maestro): o localizador de cada linha já
        # é o começo do texto, e o trecho são linhas da unidade que vai junto. O registro e a tela seguem inteiros.
        mesa = mock.Mock(enxuto=lambda: True)
        enviado = para_o_modelo(lido, 'ler', mesa)
        self.assertTrue(all('localizador' not in i for i in enviado['unidade_completa']))
        self.assertEqual([i['texto'] for i in enviado['unidade_completa']], [i['texto'] for i in lido['unidade_completa']])
        passagem = enviado['passagem']
        self.assertNotIn('trecho', passagem)
        self.assertNotIn('localizadores', passagem)
        self.assertEqual(passagem['trecho_em'], f'unidade_completa, linhas {passagem["linha_inicio"]} a {passagem["linha_fim"]}')
        self.assertEqual(passagem['referencia'], hit['referencia'])
        self.assertEqual(passagem['localizador_inicio'], lido['passagem']['localizador_inicio'])
        self.assertIn('trecho', lido['passagem'])
        self.assertIn('localizador', lido['unidade_completa'][0])
        self.assertLess(len(json.dumps(enviado, ensure_ascii=False)), 0.65 * len(json.dumps(lido, ensure_ascii=False)))
        # Os outros formatos vão como antes: o arquivo de texto do caso, lido pelo mesmo caminho.
        outro = self.tool(identificador, 'buscar', consulta='valor')['resultados']
        texto_simples = next(r for r in outro if r.get('formato') is None)
        lido_texto = self.tool(identificador, 'ler', referencia=texto_simples['referencia'])
        enviado_texto = para_o_modelo(lido_texto, 'ler', mesa)
        self.assertEqual(enviado_texto['passagem']['trecho'], lido_texto['passagem']['trecho'])
        self.assertEqual(enviado_texto['unidade_completa'], lido_texto['unidade_completa'])
        # A ação texto segue lendo o original, linha por linha do arquivo.
        texto = self.tool(identificador, 'texto', documento=documento['id'], inicio=180, limite=1)
        self.assertIn('1583975214.00', texto['texto'])

    def test_windows_1252_pela_conversa(self):
        pasta = self.root / 'recebidos_cp1252'
        pasta.mkdir()
        (pasta / 'despesas.csv').write_bytes('ÓRGÃO;VALOR\nMinistério Sintético;"1.234,56"\n'.encode('cp1252'))
        (pasta / 'tabela.tab').write_text('nome\tvalor\nbeta\t7\n', encoding='utf-8')
        recibo = cadastro.cadastrar(self.root, 'alpha', [pasta / 'despesas.csv', pasta / 'tabela.tab'], natureza='sinteticos')
        por_nome = {i['nome_recebido']: i for i in recibo['arquivos']}
        self.assertEqual(por_nome['despesas.csv']['extracao_office']['codificacao'], 'windows-1252')
        self.assertEqual(por_nome['tabela.tab']['extracao_office']['estado'], 'extraido')
        documento = por_nome['despesas.csv']['documento_id']
        identificador = self.start()
        hit = self.tool(identificador, 'buscar', consulta='Ministério', documentos=[documento])['resultados'][0]
        self.assertIn('L0002 C001 (ÓRGÃO)', hit['localizadores_com_termo'])
        texto = self.tool(identificador, 'texto', documento=documento)
        self.assertEqual((texto['codificacao'], texto['texto'].splitlines()[1]), ('windows-1252', 'Ministério Sintético;"1.234,56"'))

    def test_acao_texto_recusa_o_que_o_cadastro_recusa(self):
        # B1 da Coruja (e146f04e): o UTF-16 (Texto Unicode do Excel) fica pendente no cadastro e a ação texto o devolvia como
        # Windows-1252 «lido», com os nulos, e o JSON passava do corte. Agora as duas leem com a mesma decodificação.
        pasta = self.root / 'recebidos_utf16'
        pasta.mkdir()
        arquivos = {'planilha_unicode.csv': csv_sintetico(20, 30).encode('utf-16'),
                    'relato_utf16.txt': 'relato sintético\n'.encode('utf-16'),
                    'imagem_renomeada.tab': b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR' + bytes(range(1, 40)),
                    'binario_sem_nulo.csv': bytes([0x81, 0x41, 0x0a])}
        for nome, conteudo in arquivos.items():
            (pasta / nome).write_bytes(conteudo)
        recibo = cadastro.cadastrar(self.root, 'alpha', [pasta / n for n in arquivos], natureza='sinteticos')
        por_nome = {i['nome_recebido']: i for i in recibo['arquivos']}
        self.assertEqual(por_nome['planilha_unicode.csv']['extracao_office']['recusa'], 'mal_formado')
        identificador = self.start()
        for nome, frase in (('planilha_unicode.csv', 'byte nulo'), ('relato_utf16.txt', 'byte nulo'),
                            ('imagem_renomeada.tab', 'byte nulo'), ('binario_sem_nulo.csv', 'nem em UTF-8 nem em Windows-1252')):
            with self.subTest(nome), self.assertRaisesRegex(ValueError, frase) as pego:
                self.tool(identificador, 'texto', documento=por_nome[nome]['documento_id'])
            self.assertNotIn('codec', str(pego.exception))
        # O texto comum em UTF-8 segue como antes, sem a chave codificacao.
        comum = self.tool(identificador, 'texto', documento='D001')
        self.assertNotIn('codificacao', comum)

    def test_bloco_pela_conversa_busca_le_e_cita_por_linha(self):
        pasta = self.root / 'recebidos_blocos'
        pasta.mkdir()
        (pasta / 'gastos_longos.csv').write_text('n,valor\n' + ''.join(f'{i},gasto{i:03d}\n' for i in range(1, 101)),
                                                 encoding='utf-8')
        with mock.patch.object(extrair_csv, 'REGISTROS_SEPARADOS', 50):
            cadastro.cadastrar(self.root, 'alpha', [pasta / 'gastos_longos.csv'], natureza='sinteticos')
        documento = next(d['id'] for d in ler_json(self.root / 'casos/alpha/manifesto.json')['documentos']
                         if d['arquivo'].endswith('gastos_longos.csv'))
        identificador = self.start()
        hit = self.tool(identificador, 'buscar', consulta='gasto077', documentos=[documento])['resultados'][0]
        self.assertEqual(hit['localizadores_com_termo'], ['L0078 C002 (valor)'])
        lido = self.tool(identificador, 'ler', referencia=hit['referencia'])
        locais = [i['localizador'] for i in lido['unidade_completa']]
        # 2 linhas por registro: blocos de 20 registros (40 linhas, uma passagem); o do 78 vai do 62 ao 81
        self.assertEqual((locais[0], locais[-1], len(locais)), ('L0062 C001 (n)', 'L0081 C002 (valor)', 40))
        # A citação é por linha, como antes: a linha da célula dentro da passagem.
        ctx = self.manager.contexts[identificador]
        linha = next(i['linha'] for i in lido['unidade_completa'] if i['localizador'] == 'L0078 C002 (valor)')
        identidade = cobertura(self.root, ctx['meta']['caso'], ctx['meta']['rodada'])
        evidencia = {'id': 'E001', 'documento_id': documento, 'modo': 'indexada', 'original': hit['original'],
                     'original_sha256': hit['original_sha256'], 'fonte_textual': hit['fonte_textual'],
                     'fonte_sha256': hit['fonte_sha256'],
                     'indice': {'geracao': 'v1', 'referencia': hit['referencia_sqlite'], 'indice_id': identidade['indice_id'],
                                'banco_sha256': identidade['banco_sha256']},
                     'localizador': {'tipo': 'linhas', 'pagina_pdf': None, 'linha_inicio': linha, 'linha_fim': linha,
                                     'descricao': ''},
                     'trecho': 'gasto077', 'atribuicao': 'Fonte sintética', 'contexto': 'Teste.', 'limitacoes': 'Sintético.'}
        self.assertEqual(conferir_evidencia(self.root, ctx['meta']['caso'], ctx['meta']['rodada'], evidencia)['evidencia']['trecho'],
                         'gasto077')

    def test_csv_cadastrado_antes_ganha_a_copia_so_ao_ser_reenviado(self):
        _, documento = self.cadastrar()
        # Como ficava um CSV cadastrado antes desta versão: sem extração e sem cópia.
        caminho = self.root / 'casos/alpha/manifesto.json'
        manifesto = ler_json(caminho)
        antigo = next(d for d in manifesto['documentos'] if d['id'] == documento['id'])
        antigo.pop('extracao_office')
        antigo['derivados'] = []
        escrever_json(caminho, manifesto)
        self.assertTrue(cadastro._precisa_extrair('office', antigo, 'cadastro', False))
        _, reenviado = self.cadastrar()
        self.assertEqual(reenviado['id'], documento['id'])
        self.assertEqual(reenviado['extracao_office']['estado'], 'extraido')
        self.assertEqual([d['tipo'] for d in reenviado['derivados']], ['texto_extraido_csv'])


if __name__ == '__main__':
    unittest.main()


class CsvAcimaDoTetoNaFilaTest(fila_testes.Base):
    def test_o_motivo_chega_a_tela_com_codigo_e_ao_recibo(self):
        acima = b'n,valor\n' + b''.join(b'%d,v%d\n' % (i, i) for i in range(1, 5))
        with mock.patch.object(extrair_csv, 'LIMITE_CELULAS', 5):
            lote = self.fila.receber('alpha', fila_testes.gravador(('gastos.csv', acima), ('torto.csv', b'n\x00\n1\n')),
                                     natureza='sinteticos')
            resposta = self.fila.aguardar(lote, 60)
        frase = ('Tem 10 células preenchidas, acima do limite de 5; envie um recorte com menos colunas ou menos linhas '
                 '(por exemplo, só as colunas da pergunta). O original fica preservado.')
        self.assertEqual(resposta['arquivos'][0]['extracao_office']['mensagem'], frase)   # o recibo do cadastro
        gastos, torto = self.publico(lote)['arquivos']
        self.assertEqual((gastos['estado'], gastos['extracao'], gastos['motivo']), ('pronto', 'erro', frase))
        # o teto de teste não é o de 1 milhão: sem código, a tela em inglês cai no genérico com a frase
        self.assertNotIn('codigo', gastos)
        self.assertEqual((torto['estado'], torto['extracao'], torto['motivo']), ('pronto', 'erro', None))
        self.assertNotIn('codigo', torto)

    def test_com_o_teto_de_verdade_vai_o_codigo(self):
        frase = ('Tem 1000001 células preenchidas, acima do limite de 1 milhão; envie um recorte com menos colunas ou '
                 'menos linhas (por exemplo, só as colunas da pergunta). O original fica preservado.')
        estado = {'arquivos': [{'indice': 0, 'estado': 'pronto', 'extracao': 'erro', 'motivo': frase},
                               {'indice': 1, 'estado': 'falha', 'extracao': 'erro', 'motivo': 'Teto do processo.'}]}
        um, dois = fila_extracao.estado_publico({'caso': 'alpha'}, estado)['arquivos']
        self.assertEqual((um['codigo'], um['parametros']), ('csv_celulas', {'celulas': 1000001}))
        self.assertNotIn('codigo', dois)
