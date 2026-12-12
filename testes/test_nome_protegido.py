"""O nome recebido de um documento de fonte protegida não aparece para ninguém (P56; Coruja sobre o D1(a)).

Marca D001 como protegido e percorre as leituras que apresentam documentos (inventário, caderno, notas, busca, seletor, retomada, diligências, LAI,
dossiê, exportação, o acervo da conversa e o que vai ao modelo): em nenhuma resposta aparece o nome recebido nem o nome do arquivo. O documento
que não é protegido continua com o nome. Sem modelo e sem rede.
"""
import json
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apuracao
import caderno
import codex_apuracao
import continuidade
import exportar_apuracao
import fonte_protegida
import interface_pesquisa
import origens
from test_dossie import Base, CONTA

OPERACOES = [
    ('inventario', {}), ('analises', {}), ('apuracao-listar', {}), ('apuracao-notas', {}), ('caderno-documentos', {}), ('caderno-listar', {}),
    ('diligencias-listar', {}), ('evidencia-buscar', {'origem': 'tudo', 'texto': '', 'limite': 50}), ('evidencia-buscar', {'origem': 'caderno', 'texto': '', 'limite': 50}),
    ('evidencia-buscar', {'origem': 'ia', 'texto': '', 'limite': 50}), ('hipoteses-quadro', {}), ('mapa-ver', {}), ('linha-tempo-listar', {}),
    ('tabelas-listar', {}), ('sugestoes-listar', {'quadro': 'mapa'}), ('entrevistas-listar', {}), ('lai-listar', {}), ('publicacao-listar', {}),
    ('origem-listar', {}), ('ocr-listar', {}), ('outro-lado-listar', {}), ('redacao-listar', {}), ('redacao-pendencias', {}), ('dossie-geracoes', {}),
    ('buscar', {'rodada': 'R001', 'termo': 'valor'}), ('ler', {'rodada': 'R001'}), ('cobertura', {'rodada': 'R001'}),
]


class Varredura(Base):
    def setUp(self):
        super().setUp()
        self.doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        self.nome = self.doc['nome_recebido']
        self.arquivo = Path(caderno.contexto(self.root, 'alpha')[0]['manifesto']['documentos'][0]['arquivo']).name
        # Antes de protegerem o documento, o nome entra em nota do caderno, na busca e na conversa: o que está guardado também se esconde.
        docs = caderno.documentos(self.root, 'alpha')
        self.nota = caderno.salvar(self.root, {
            'caso': 'alpha', 'origem_id': docs['origem_id'], 'documento_id': 'D001', 'documento_sha256': self.doc['sha256'], 'pagina_pdf': None,
            'localizador': 'Linha 1', 'trecho': 'A fonte declara valor 12.', 'titulo': 'Trecho do documento', 'anotacao': '', 'autor': 'Ana Lima',
            'tipo': 'trecho', 'transcricao_manual': False, 'requisicao_id': uuid.uuid4().hex})
        self.assertIn(self.nome, json.dumps(caderno.documentos(self.root, 'alpha')), 'antes de proteger o nome aparece')
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001',
                                      'documento_sha256': self.doc['sha256'], 'tipo': 'fonte_protegida'}, CONTA)

    def sem_nome(self, resposta, onde):
        texto = json.dumps(resposta, ensure_ascii=False, default=str)
        self.assertNotIn(self.nome, texto, f'{onde}: o nome recebido apareceu')
        self.assertNotIn(self.arquivo, texto, f'{onde}: o nome do arquivo apareceu')

    def test_nenhuma_leitura_traz_o_nome_recebido_nem_o_nome_do_arquivo(self):
        respondidas = []
        for operacao, extra in OPERACOES:
            try:
                resposta = interface_pesquisa.executar(self.root, operacao, {'caso': 'alpha', **extra})
            except ValueError:
                continue  # nem toda leitura serve a esta apuração de teste: o que responde é o que se confere
            respondidas.append(operacao)
            self.sem_nome(resposta, operacao)
        for operacao in ('inventario', 'caderno-documentos', 'caderno-listar', 'apuracao-notas', 'evidencia-buscar', 'origem-listar', 'redacao-listar', 'dossie-geracoes'):
            self.assertIn(operacao, respondidas, f'{operacao} tem de responder nesta apuração de teste')

    def test_o_inventario_do_caderno_mostra_o_nome_publico_e_o_documento_nao_protegido_continua_com_o_nome(self):
        resposta = interface_pesquisa.executar(self.root, 'caderno-documentos', {'caso': 'alpha'})
        por_id = {d['documento_id']: d for d in resposta['documentos']}
        self.assertEqual(por_id['D001']['nome_recebido'], 'Documento de fonte protegida D001')
        outros = [d for i, d in por_id.items() if i != 'D001']
        if outros:
            self.assertTrue(all(d['nome_recebido'] != fonte_protegida.rotulo(d['documento_id']) for d in outros))

    def test_a_nota_do_caderno_guardada_com_o_nome_sai_sem_ele(self):
        notas = interface_pesquisa.executar(self.root, 'caderno-listar', {'caso': 'alpha'})
        self.sem_nome(notas, 'caderno-listar')
        detalhe = interface_pesquisa.executar(self.root, 'caderno-detalhe', {'caso': 'alpha', 'registro_id': self.nota['registro']['id'], 'sha256': self.nota['sha256']})
        self.sem_nome(detalhe, 'caderno-detalhe')
        self.assertIn('Documento de fonte protegida D001', json.dumps(detalhe, ensure_ascii=False))

    def test_a_retomada_a_exportacao_e_a_lai_nao_trazem_o_nome(self):
        self.sem_nome(fonte_protegida.ocultar(self.root, 'alpha', continuidade.executar_resumo(self.root, {'caso': 'alpha'}, None, lambda caso: [])), 'continuidade-resumo')
        estado = fonte_protegida.ocultar(self.root, 'alpha', apuracao.listar(self.root, 'alpha'))
        for formato in ('md', 'csv', 'json'):
            try:
                conteudo, _ = exportar_apuracao.exportar(estado, formato)
            except ValueError:
                continue
            self.sem_nome(conteudo.decode('utf-8', 'replace') if isinstance(conteudo, bytes) else conteudo, f'exportação {formato}')

    def test_o_acervo_e_o_que_vai_ao_modelo_levam_o_nome_publico(self):
        origem, _ = caderno.contexto(self.root, 'alpha')
        conversas = codex_apuracao.Conversas.__new__(codex_apuracao.Conversas)
        conversas.root = self.root
        acervo = conversas._apresentacao(origem['manifesto'])
        self.sem_nome(acervo, 'acervo da conversa')
        self.assertEqual(next(d for d in acervo['documentos'] if d['id'] == 'D001')['nome_recebido'], 'Documento de fonte protegida D001')
        recibo = fonte_protegida.ocultar_campos_de_nome(self.root, 'alpha', {'fontes': [{'documento_id': 'D001', 'nome_documento': self.nome,
                                                                                         'original': 'entradas/' + origem['manifesto']['documentos'][0]['arquivo']}]})
        self.assertEqual(recibo['fontes'][0]['nome_documento'], 'Documento de fonte protegida D001')
        self.assertTrue(recibo['fontes'][0]['original'].startswith('entradas/'), 'o caminho que o corpus congelado confere não muda')

    def test_a_regra_unica_de_nome_publico(self):
        self.assertEqual(origens.nome_publico(self.root, 'alpha', 'D001', self.nome), 'Documento de fonte protegida D001')
        self.assertEqual(origens.nome_publico(self.root, 'alpha', 'D002', 'outro.txt'), 'outro.txt')
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}))
        self.assertEqual(fonte_protegida.protegidos(self.root, 'inexistente'), frozenset())
        self.assertEqual(fonte_protegida.ocultar(self.root, None, {'a': self.nome}), {'a': self.nome}, 'sem apuração não há o que esconder')

    def test_o_nome_continua_so_no_manifesto_congelado(self):
        origem, _ = caderno.contexto(self.root, 'alpha')
        self.assertEqual(origem['manifesto']['documentos'][0]['nome_recebido'], self.nome, 'o manifesto não muda')


class FalhaFechadaTest(Varredura):
    """A proteção falha fechada: o registro de origem de um protegido que se corrompe não deixa o documento sem proteção."""
    def arquivo_do_registro(self):
        pasta = origens.COLECAO.pasta(self.root, 'alpha')
        return sorted(next(p for p in pasta.glob('O*') if p.is_dir()).glob('*.json'))[0]

    def adulterar(self):
        """Muda o tipo do registro para um valor que a regra recusa: o histórico deixa de se ler (divergente), com o documento ainda legível no arquivo."""
        arquivo = self.arquivo_do_registro()
        texto = arquivo.read_text(encoding='utf-8')
        assert '"tipo": "fonte_protegida"' in texto
        arquivo.write_text(texto.replace('"tipo": "fonte_protegida"', '"tipo": "adulterado"'), encoding='utf-8')

    def varrer(self, onde):
        respondidas = 0
        for operacao, extra in OPERACOES:
            if operacao == 'origem-listar':
                continue  # a lista de origens mostra a própria divergência; o nome é o que se confere
            try:
                resposta = interface_pesquisa.executar(self.root, operacao, {'caso': 'alpha', **extra})
            except ValueError:
                continue
            respondidas += 1
            self.sem_nome(resposta, f'{onde}: {operacao}')
        self.assertGreater(respondidas, 8)

    def test_registro_divergente_continua_protegendo_o_documento_dele(self):
        self.adulterar()
        self.assertTrue(origens.COLECAO.listar(self.root, 'alpha')[0]['divergente'], 'o registro está divergente')
        self.assertNotIn('D001', origens.por_documento(self.root, 'alpha'), 'a regra de origens não o vê mais')
        todos = {d['documento_id'] for d in caderno.documentos(self.root, 'alpha')['documentos']}
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(todos), 'registro adulterado não se atribui com certeza: todos protegidos')
        self.varrer('registro adulterado')

    def test_registro_ilegivel_protege_todos_os_documentos_da_apuracao_ate_alguem_conferir(self):
        self.arquivo_do_registro().write_text('{não é json', encoding='utf-8')
        divergencias = fonte_protegida.divergencias(self.root, 'alpha')
        self.assertTrue(divergencias['todos'])
        todos = {d['documento_id'] for d in caderno.documentos(self.root, 'alpha')['documentos']}
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(todos))
        self.varrer('registro ilegível')

    def test_o_inventario_marca_a_divergencia_para_conferir(self):
        self.adulterar()
        inventario = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        self.assertEqual([r['documento_id'] for r in inventario['origens_divergentes']], ['D001'])
        self.assertTrue(all(d['origem_divergente'] for d in inventario['documentos']), 'todos protegidos até conferir')
        self.assertTrue(inventario['origens_divergentes_sem_documento'])
        self.arquivo_do_registro().write_text('lixo', encoding='utf-8')
        todos = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        self.assertTrue(todos['origens_divergentes_sem_documento'] and all(d['origem_divergente'] for d in todos['documentos']))

    def test_o_dossie_trata_o_documento_de_registro_divergente_como_protegido(self):
        import dossie
        self.adulterar()
        modelo = dossie.montar(self.root, 'alpha', self.record['id'])
        evidencias = [e for a in modelo['afirmacoes'] for e in a['evidencias'] if e.get('disponivel') and e['documento_id'] == 'D001']
        self.assertTrue(evidencias)
        for e in evidencias:
            self.assertEqual((e['documento']['nome'], e['documento']['rotulo']), (None, 'Documento de fonte protegida D001'))
        self.sem_nome(modelo, 'dossiê')

    def test_sem_divergencia_nada_muda_e_o_inventario_nao_marca(self):
        inventario = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        self.assertEqual((inventario['origens_divergentes'], inventario['origens_divergentes_sem_documento']), ([], False))
        self.assertFalse(any(d['origem_divergente'] for d in inventario['documentos']))
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}))


class UniaoDeRegistrosTest(Base):
    """P61 (Coruja): a regra da união: protegido se qualquer registro, versão ou evento marca; o que não se atribui com certeza protege todos."""

    def setUp(self):
        super().setUp()
        docs = caderno.documentos(self.root, 'alpha')['documentos']
        self.todos = {d['documento_id'] for d in docs}
        self.doc = {d['documento_id']: d for d in docs}
        self.nome = self.doc['D001']['nome_recebido']
        self.arquivo = Path(caderno.contexto(self.root, 'alpha')[0]['manifesto']['documentos'][0]['arquivo']).name

    def registrar(self, documento='D001', tipo='fonte_protegida', **extra):
        return origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': documento,
                                             'documento_sha256': self.doc[documento]['sha256'], 'tipo': tipo, **extra}, CONTA)

    def registrar_download(self, documento='D001'):
        return self.registrar(documento, tipo='download', url='https://exemplo.gov.br/arquivo', baixado_em={'data': '2026-11-20', 'hora': '09:00', 'fuso': 'America/Sao_Paulo'})

    def proteger(self, registro):
        """Um segundo evento no mesmo registro (o encadeamento passa a depender do primeiro): a origem, que era um download, passa a ser fonte protegida."""
        return origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': registro['id'],
                                             'anterior_sha256': registro['sha256'], 'tipo': 'fonte_protegida'}, CONTA)

    def eventos(self, registro):
        return sorted((origens.COLECAO.pasta(self.root, 'alpha') / registro['id']).glob('*.json'))

    def sem_nome(self, onde):
        for operacao, extra in OPERACOES:
            try:
                resposta = interface_pesquisa.executar(self.root, operacao, {'caso': 'alpha', **extra})
            except ValueError:
                continue
            texto = json.dumps(resposta, ensure_ascii=False, default=str)
            self.assertNotIn(self.nome, texto, f'{onde}: {operacao}')
            self.assertNotIn(self.arquivo, texto, f'{onde}: {operacao}')

    def test_b1_o_primeiro_evento_adulterado_para_outro_documento_nao_desprotege_o_d001(self):
        registro = self.proteger(self.registrar_download())
        primeiro = self.eventos(registro)[0]
        primeiro.write_text(primeiro.read_text(encoding='utf-8').replace('"documento_id": "D001"', '"documento_id": "D002"'), encoding='utf-8')
        self.assertTrue(origens.COLECAO.listar(self.root, 'alpha')[0]['divergente'])
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(self.todos), 'a divergência protege todos, não só o D002 que o evento passou a citar')
        self.sem_nome('B1')

    def test_b2_dois_registros_validos_do_mesmo_documento_a_marca_de_protegido_vale_qualquer_que_seja_a_idade(self):
        antigo = self.registrar(tipo='download', url='https://exemplo.gov.br/arquivo', baixado_em={'data': '2026-11-20', 'hora': '09:00', 'fuso': 'America/Sao_Paulo'})
        arquivo = self.eventos(antigo)[0]
        original = arquivo.read_bytes()
        arquivo.write_bytes(original.replace(b'"tipo": "download"', b'"tipo": "adulterado"'))  # divergente: a regra de uma origem por documento não o vê
        protegido = self.registrar()  # criado durante a divergência
        arquivo.write_bytes(original)  # restaurado byte a byte (o livro de registros confere o hash do evento): dois registros válidos para o D001
        validos = [i for i in origens.COLECAO.listar(self.root, 'alpha') if not i['divergente']]
        self.assertEqual(len(validos), 2)
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}), 'a união: o mais novo é o que marca, e vale')
        self.assertEqual(origens.por_documento(self.root, 'alpha')['D001']['tipo'], 'fonte_protegida', 'nem a origem mostrada é a do mais velho')
        self.assertIn(protegido['id'], {i['id'] for i in validos})
        self.sem_nome('B2')

    def test_b2_o_inverso_o_protegido_mais_velho_continua_valendo_se_um_registro_novo_diz_outra_coisa(self):
        antigo = self.registrar()
        arquivo = self.eventos(antigo)[0]
        original = arquivo.read_bytes()
        arquivo.write_bytes(original.replace(b'"tipo": "fonte_protegida"', b'"tipo": "adulterado"'))
        self.registrar(tipo='remetente_institucional', remetente='Órgão X')
        arquivo.write_bytes(original)  # byte a byte: o livro de registros confere o hash do evento
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}))
        self.assertEqual(origens.por_documento(self.root, 'alpha')['D001']['tipo'], 'fonte_protegida')
        self.sem_nome('B2 inverso')

    def dois_registros_do_d001(self, velho: dict, novo: dict):
        """Dois registros legíveis do D001, como no B2: o velho fica divergente enquanto o novo é criado (a regra de uma origem por documento não
        o vê) e depois volta ao que era."""
        antigo = self.registrar(**velho)
        arquivo = self.eventos(antigo)[0]
        original = arquivo.read_text(encoding='utf-8')
        arquivo.write_text(original.replace(f'"tipo": "{velho["tipo"]}"', '"tipo": "adulterado"'), encoding='utf-8')
        self.assertEqual([d['id'] for d in origens.listar(self.root, 'alpha')['divergentes']], [antigo['id']], 'enquanto diverge, a tela o lista')
        recente = self.registrar(**novo)
        arquivo.write_text(original, encoding='utf-8')
        self.assertEqual(len([i for i in origens.COLECAO.listar(self.root, 'alpha') if not i['divergente']]), 2)
        return antigo, recente

    def linha_do_d001(self, resposta):
        return next(linha for linha in resposta['documentos'] if linha['documento_id'] == 'D001')

    DOWNLOAD = {'tipo': 'download', 'url': 'https://exemplo.gov.br/arquivo', 'baixado_em': {'data': '2026-11-20', 'hora': '09:00', 'fuso': 'America/Sao_Paulo'}}

    def test_c10_a_tela_das_origens_mostra_o_protegido_mais_novo_e_nao_o_download_mais_velho(self):
        """C10 da segunda passada da Tranca: com dois registros legíveis do mesmo documento, ``origens.listar`` ficava com o mais velho e calculava
        ``protegida`` por ele. Agora mostra o mesmo registro de ``por_documento``: o de fonte protegida, senão o mais novo."""
        _, recente = self.dois_registros_do_d001(self.DOWNLOAD, {'tipo': 'fonte_protegida'})
        linha = self.linha_do_d001(origens.listar(self.root, 'alpha'))
        self.assertEqual(linha['origem'], origens.por_documento(self.root, 'alpha')['D001'])
        self.assertEqual((linha['origem']['id'], linha['origem']['tipo'], linha['nome_recebido']), (recente['id'], 'fonte_protegida', None))
        pela_rota = self.linha_do_d001(interface_pesquisa.executar(self.root, 'origem-listar', {'caso': 'alpha'}))
        self.assertEqual((pela_rota['origem']['id'], pela_rota['origem']['tipo']), (recente['id'], 'fonte_protegida'))

    def test_c10_sem_protegido_a_tela_das_origens_mostra_o_mais_novo(self):
        antigo, recente = self.dois_registros_do_d001(self.DOWNLOAD, {'tipo': 'remetente_institucional', 'remetente': 'Órgão X'})
        linha = self.linha_do_d001(origens.listar(self.root, 'alpha'))
        self.assertEqual(linha['origem'], origens.por_documento(self.root, 'alpha')['D001'])
        self.assertEqual((linha['origem']['id'], linha['origem']['tipo']), (recente['id'], 'remetente_institucional'), f'não o mais velho ({antigo["id"]})')
        self.assertEqual(linha['nome_recebido'], self.nome, 'sem fonte protegida, o nome aparece como antes')

    def test_c10_o_protegido_mais_velho_continua_na_tela_se_um_registro_novo_diz_outra_coisa(self):
        antigo, _ = self.dois_registros_do_d001({'tipo': 'fonte_protegida'}, {'tipo': 'remetente_institucional', 'remetente': 'Órgão X'})
        linha = self.linha_do_d001(origens.listar(self.root, 'alpha'))
        self.assertEqual(linha['origem'], origens.por_documento(self.root, 'alpha')['D001'])
        self.assertEqual((linha['origem']['id'], linha['origem']['tipo'], linha['nome_recebido']), (antigo['id'], 'fonte_protegida', None))

    def test_r3_a_correcao_de_fonte_protegida_para_outra_origem_e_recusada_com_codigo_estavel(self):
        """Coruja (R3): a marca nunca sai; aceitar a correção a mostraria como feita, sem efeito nenhum."""
        import erros
        registro = self.registrar()
        antes = len(self.eventos(registro))
        for tipo, extra in (('remetente_institucional', {'remetente': 'Órgão X'}),
                            ('download', {'url': 'https://exemplo.gov.br/arquivo', 'baixado_em': {'data': '2026-11-20', 'hora': '09:00', 'fuso': 'America/Sao_Paulo'}}),
                            ('resposta_lai', {'protocolo': '123', 'respondido_em': '2026-11-20'})):
            with self.subTest(tipo=tipo), self.assertRaisesRegex(ValueError, 'A proteção de fonte não se retira nesta versão.') as capturado:
                origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': registro['id'],
                                              'anterior_sha256': registro['sha256'], 'tipo': tipo, **extra}, CONTA)
            self.assertEqual(erros.codigo_de(str(capturado.exception)), ('protecao_nao_se_retira', {}))
        self.assertEqual(len(self.eventos(registro)), antes, 'nada foi gravado')
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}))
        # o caminho contrário continua valendo: uma origem comum passa a ser protegida
        comum = self.proteger(self.registrar_download('D002'))
        self.assertEqual(origens.detalhe(self.root, 'alpha', comum['id'])['tipo'], 'fonte_protegida')
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001', 'D002'}))

    def test_r1_a_pasta_dos_registros_virada_arquivo_protege_todos(self):
        import shutil
        self.registrar()
        pasta = origens.COLECAO.pasta(self.root, 'alpha')
        shutil.rmtree(pasta)
        pasta.write_text('{}', encoding='utf-8')  # quadros/origens virou arquivo
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(self.todos))
        inventario = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        self.assertNotIn(self.nome, json.dumps(inventario, ensure_ascii=False), 'o nome não aparece no inventário')
        self.assertTrue(inventario['origens_divergentes_sem_documento'])
        self.assertEqual(len(inventario['origens_divergentes']), 1, 'o inventário diz por que todos estão protegidos (N1)')
        self.assertIsNone(inventario['origens_divergentes'][0]['documento_id'])
        pasta.unlink()
        pasta.parent.rename(pasta.parent.with_name('quadros_original'))
        pasta.parent.write_text('{}', encoding='utf-8')  # e a pasta de cima (quadros) virou arquivo
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(self.todos))
        de_cima = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        self.assertNotIn(self.nome, json.dumps(de_cima, ensure_ascii=False))
        self.assertEqual(len(de_cima['origens_divergentes']), 1)

    def test_r2_ds_store_e_desktop_ini_nao_acendem_o_aviso_mas_qualquer_outra_coisa_sim(self):
        registro = self.registrar()
        pasta = origens.COLECAO.pasta(self.root, 'alpha')
        for nome in ('.DS_Store', 'desktop.ini'):
            (pasta / nome).write_bytes(b'x')
            (pasta / registro['id'] / nome).write_bytes(b'x')
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}), 'os dois nomes de arquivo, nos dois níveis, são ignorados')
        inventario = interface_pesquisa.executar(self.root, 'inventario', {'caso': 'alpha'})
        self.assertEqual((inventario['origens_divergentes'], inventario['origens_divergentes_sem_documento']), ([], False))
        for estranho in ('notas.txt', 'Thumbs.db'):
            (pasta / estranho).write_bytes(b'x')
            self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(self.todos), estranho)
            (pasta / estranho).unlink()
        (pasta / '.DS_Store').unlink()
        (pasta / '.DS_Store').mkdir()  # uma PASTA com esse nome não é o arquivo do sistema: protege todos
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(self.todos))

    def test_r1_pasta_com_sufixo_maiusculas_ou_arquivo_no_lugar_de_pasta_protege_todos(self):
        import shutil
        registro = self.registrar()
        pasta = origens.COLECAO.pasta(self.root, 'alpha')
        copia = pasta.parent / '_origens_copia'

        def sufixo():
            (pasta / registro['id']).rename(pasta / (registro['id'] + '.bak'))

        def maiusculas():
            (pasta / registro['id']).rename(pasta / registro['id'].upper())

        def arquivo():
            shutil.rmtree(pasta / registro['id'])
            (pasta / registro['id']).write_text('{}', encoding='utf-8')

        def evento_fora_do_padrao():
            self.eventos(registro)[0].rename(pasta / registro['id'] / 'evento.json.orig')

        def pasta_solta():
            (pasta / 'qualquer_coisa').mkdir()

        for nome, quebrar in (('sufixo', sufixo), ('maiusculas', maiusculas), ('arquivo', arquivo), ('evento_fora_do_padrao', evento_fora_do_padrao),
                              ('pasta_solta', pasta_solta)):
            with self.subTest(caso=nome):
                shutil.rmtree(copia, ignore_errors=True)
                shutil.copytree(pasta, copia)
                quebrar()
                self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(self.todos), nome)
                if nome in ('sufixo', 'arquivo'):  # a varredura das respostas é cara: duas das cenas bastam, as outras conferem a regra
                    self.sem_nome(f'R1 {nome}')
                shutil.rmtree(pasta)
                shutil.move(str(copia), str(pasta))
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}), 'restaurado: só o D001')

    def test_tipo_errado_ou_evento_sem_documento_tambem_protege_todos(self):
        registro = self.registrar()
        arquivo = self.eventos(registro)[0]
        original = arquivo.read_bytes()
        for antes, troca in ((b'"tipo": "fonte_protegida"', b'"tipo": "inventado"'), (b'"documento_id": "D001"', b'"documento_id": null')):
            with self.subTest(troca=troca):
                arquivo.write_bytes(original.replace(antes, troca))
                self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(self.todos))
                arquivo.write_bytes(original)  # byte a byte: o livro de registros confere o hash do evento
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}))

    def test_a_preparacao_de_uma_gravacao_em_curso_nao_conta_como_registro_fora_do_padrao(self):
        self.registrar()
        (origens.COLECAO.pasta(self.root, 'alpha') / '.preparacao_abc').mkdir()
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}))

    def test_a_trava_vazia_de_uma_gravacao_em_curso_nao_conta_como_registro_e_com_algo_dentro_conta(self):
        """A pasta ``.trava`` (``evidencias._trava``) existe durante toda gravação de origem: contada como registro fora do padrão, toda resposta no meio de
        uma gravação protegia todos os documentos. Vazia, não esconde nada; com algo dentro (um registro com esse nome), protege todos."""
        registro = self.registrar()
        pasta = origens.COLECAO.pasta(self.root, 'alpha')
        (pasta / '.trava').mkdir()
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset({'D001'}))
        self.assertFalse(fonte_protegida.divergencias(self.root, 'alpha')['todos'])
        (pasta / '.trava').rmdir()
        (pasta / registro['id']).rename(pasta / '.trava')
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset(self.todos))
        # O registro fora do padrão e, com o livro de registros ativo (gancho da criação, P66), o registro que sumiu do lugar.
        self.assertEqual(sorted(r['id'] for r in fonte_protegida.divergencias(self.root, 'alpha')['registros']), sorted(['.trava', registro['id']]))

    def test_sem_nenhum_registro_nada_e_protegido(self):
        self.assertEqual(fonte_protegida.protegidos(self.root, 'alpha'), frozenset())


if __name__ == '__main__':
    unittest.main()
