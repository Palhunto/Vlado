"""Dossiê de verificação, D4: o PDF (R-DOS-4, R-DOS-10) e o recorte do original, que só chega pronto do processo isolado (SEG-01).

O PDF sai do mesmo modelo do JSON; um teste compara os dois. O recorte é injetado (o real é a tarefa do trabalhador isolado da Viga); nenhum
módulo do dossiê abre PDF. Sem modelo e sem rede.
"""
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch
import uuid
import zipfile

from pypdf import PdfReader
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dossie
import dossie_pacote
import dossie_pdf
import dossies
import origens
import rotas_dossie
from test_dossie import Base, CONTA, QUANDO

AGORA = datetime(2026, 11, 29, 15, 0, 0, tzinfo=timezone.utc)
SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'


def png(cor=(200, 30, 30), tamanho=(120, 60)) -> bytes:
    saida = io.BytesIO()
    Image.new('RGB', tamanho, cor).save(saida, 'PNG')
    return saida.getvalue()


def texto_do_pdf(conteudo: bytes) -> str:
    leitor = PdfReader(io.BytesIO(conteudo))
    return '\n'.join(pagina.extract_text() for pagina in leitor.pages)


def limpo(texto: str) -> str:
    return re.sub(r'\s+', '', texto)


class Modelo(Base):
    def modelo(self, **extra):
        m = dossie.montar(self.root, 'alpha', self.record['id'], agora=AGORA, **extra)
        m['geracao'] = {'id': 'Z' + 'a' * 32, 'numero': 1, 'versao': 'interno', 'destinatario': None, 'gerado_por': 'Ana Lima', 'gerado_em_utc': AGORA.isoformat()}
        m['vlado'] = {'versao_dos_prompts': '1.5.0', 'commit': 'a' * 40}
        m['pacote'] = {'arquivos': [{'caminho': 'originais/D001.txt', 'sha256': 'b' * 64, 'bytes': 3, 'documento_id': 'D001', 'tipo': 'original'}], 'nao_incluidos': []}
        return m

    def com_pagina(self, modelo, pagina=2):
        """A fixture não tem PDF: a primeira evidência é dada como da página ``pagina`` de um PDF de 3 páginas, para o recorte."""
        for a in modelo['afirmacoes']:
            for e in a['evidencias']:
                if e.get('disponivel'):
                    e['localizador'] = {**e['localizador'], 'pagina_pdf': pagina}
                    e['documento']['paginas'] = 3
        return modelo


class PdfTest(Modelo):
    def test_o_pdf_e_a4_tem_cabecalho_rodape_e_total_de_paginas(self):
        pdf = dossie_pdf.gerar_pdf(self.modelo())
        self.assertTrue(pdf.startswith(b'%PDF'))
        leitor = PdfReader(io.BytesIO(pdf))
        self.assertGreaterEqual(len(leitor.pages), 3)
        caixa = leitor.pages[0].mediabox
        self.assertEqual((round(float(caixa.width)), round(float(caixa.height))), (595, 842))
        total = len(leitor.pages)
        for n, pagina in enumerate(leitor.pages, 1):
            texto = pagina.extract_text()
            self.assertIn('Dossiê de verificação · interno · versão 1 · Reportagem sintética', texto, n)
            self.assertIn(f'Página {n} de {total}', texto, n)
            self.assertIn('gerado em 29/11/2026, 15h00 UTC (12h00 em Brasília)', texto, n)

    def test_o_pdf_traz_a_capa_o_resumo_e_as_declaracoes_fixas(self):
        texto = limpo(texto_do_pdf(dossie_pdf.gerar_pdf(self.modelo())))
        for trecho in ('Dossiê de verificação', 'Antes da publicação: texto da versão 1 na Mesa, não o publicado.', 'Resumo da apuração',
                       '3 afirmações: 1 sustentadas, 1 com suporte parcial, 1 sem suporte documental, 0 apoiadas em fonte protegida',
                       'Declarações fixas', 'Este dossiê não é parecer jurídico.', 'carimbo do tempo de terceiro',
                       'O hash SHA-256 prova que o arquivo não mudou desde o recebimento'):
            self.assertIn(limpo(trecho), texto, trecho)

    def test_cada_estado_tem_sinal_e_palavra_nunca_so_cor(self):
        texto = texto_do_pdf(dossie_pdf.gerar_pdf(self.modelo()))
        for sinal, palavra in (('[+]', 'Sustentada'), ('[±]', 'Suporte parcial'), ('[–]', 'Sem suporte documental')):
            self.assertIn(f'{sinal} {palavra}', texto)

    def test_o_pdf_traz_o_que_o_json_diz_de_cada_afirmacao_e_de_cada_evidencia(self):
        """R-DOS-10, sem circularidade: a lista dos campos está escrita aqui e é comparada com o texto extraído do PDF gerado."""
        self.classificar(0)
        modelo = json.loads(json.dumps(self.modelo()))
        modelo['afirmacoes'][0]['bloqueia_a_entrega'] = True
        modelo['afirmacoes'][0]['evidencias'][0]['justificativa'] = 'Planilha do órgão, aba 2.'
        modelo['resumo']['bloqueiam_a_entrega'] = 1
        pdf = limpo(texto_do_pdf(dossie_pdf.gerar_pdf(modelo)))
        esperado = []
        for a in modelo['afirmacoes']:
            esperado += [a['identificador'], a['rotulo_do_estado'], (a['trecho_publicado'] or {}).get('texto') or a['frase_da_mesa'],
                         'Bloqueia a entrega: ' + ('sim, sem suporte documental e sem justificativa' if a['bloqueia_a_entrega'] else 'não')]
            esperado += [f'Incompleta: {x}.' for x in a['faltam_rotulos']]
            for e in a['evidencias']:
                esperado += [f'Suporte: {e["suporte"]} · estado do vínculo: {e["estado"]}',
                             'Justificativa do vínculo: ' + (e['justificativa'] or 'não registrada')]
                if e['disponivel']:
                    esperado += [e['trecho'], e['hash_do_original'], e['documento']['nome'] or e['documento']['rotulo'],
                                 f'Localizador: {e["localizador"]["legivel"]}', f'Força da evidência: {e["forca"] or "não classificada"} · papel: {e["papel"]}']
        esperado += [f'Bloqueiam a entrega: {modelo["resumo"]["bloqueiam_a_entrega"]}', f'{modelo["resumo"]["afirmacoes"]} afirmações']
        for texto in esperado:
            self.assertIn(limpo(texto), pdf, texto)
        self.assertIn('Justificativa do vínculo: Planilha do órgão, aba 2.', texto_do_pdf(dossie_pdf.gerar_pdf(modelo)))
        self.assertGreater(len(esperado), 25)
    def test_o_hash_do_original_sai_inteiro_em_grupos_de_oito(self):
        modelo = self.modelo()
        e = modelo['afirmacoes'][0]['evidencias'][0]
        texto = texto_do_pdf(dossie_pdf.gerar_pdf(modelo))
        self.assertEqual(dossie_pdf.hash_em_grupos('a' * 64), ' '.join(['a' * 8] * 8))
        self.assertIn(limpo(e['hash_do_original']), limpo(texto))

    def test_o_pdf_e_deterministico(self):
        modelo = self.modelo()
        self.assertEqual(dossie_pdf.gerar_pdf(modelo), dossie_pdf.gerar_pdf(modelo))
        outro = self.modelo()
        outro['cabecalho']['titulo'] = 'Outro título'
        self.assertNotEqual(dossie_pdf.gerar_pdf(modelo), dossie_pdf.gerar_pdf(outro))

    def test_data_e_hora_saem_em_utc_e_em_brasilia(self):
        self.assertEqual(dossie_pdf.data_hora('2026-11-26T17:40:00+00:00'), '26/11/2026, 17h40 UTC (14h40 em Brasília)')
        self.assertEqual(dossie_pdf.data_hora('2026-11-26T17:40:00Z'), '26/11/2026, 17h40 UTC (14h40 em Brasília)')
        self.assertEqual(dossie_pdf.data_hora(None), 'não registrado')

    def test_a_citacao_sai_literal_com_acento_cirilico_e_grego_e_o_que_nenhuma_fonte_tem_vira_codigo_e_nao_interrogacao(self):
        modelo = self.modelo()
        modelo['afirmacoes'][0]['trecho_publicado'] = None
        modelo['afirmacoes'][0]['frase_da_mesa'] = 'Фраза Ωμέγα ção — “aspas” ‰ <b>marcação</b> & 😀 e 𠀀.'
        pdf = dossie_pdf.gerar_pdf(modelo)
        texto = limpo(texto_do_pdf(pdf))
        for literal in ('Фраза', 'Ωμέγα', 'ção', '—', '“aspas”', '‰', '<b>marcação</b>', '&'):
            self.assertIn(limpo(literal), texto, literal)
        self.assertIn('‹U+20000›', texto_do_pdf(pdf))
        self.assertIn('‹U+1F600›', texto_do_pdf(pdf), 'o emoji se desenha mas copiado do PDF viraria outro caractere: sai como código')
        self.assertIn('Caracteres que a fonte deste PDF não tem', texto_do_pdf(pdf))
        self.assertEqual(dossie_pdf.sem_glifo(modelo), {chr(0x20000), chr(0x1F600)})
        self.assertEqual(dossie_pdf.sem_glifo(self.modelo()), set())

    def test_o_que_se_copia_do_pdf_e_o_que_se_le_em_todo_caractere_desenhado(self):
        """R1 (Coruja): o mapa ToUnicode tem de devolver o mesmo caractere para tudo o que a fonte desenha, nas três fontes do texto."""
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Paragraph, SimpleDocTemplate
        cobertura = sorted(c for c in dossie_pdf._registrar_fontes() if chr(c).isprintable() and not chr(c).isspace() and chr(c) not in '<>&')
        self.assertGreater(len(cobertura), 1500)
        self.assertFalse([c for c in cobertura if c > 0xFFFF], 'nada fora do plano básico se desenha')
        ruins = []
        for fonte in ('DejaVu', 'DejaVu-Bold', 'DejaVu-Oblique'):
            estilo = ParagraphStyle('f', fontName=fonte, fontSize=9, leading=11)
            for inicio in range(0, len(cobertura), 200):
                trecho = ''.join(chr(c) for c in cobertura[inicio:inicio + 200])
                buffer = io.BytesIO()
                SimpleDocTemplate(buffer, pagesize=(2000, 400)).build([Paragraph(dossie_pdf.seguro(trecho), estilo)])
                lido = ''.join(''.join(p.extract_text().split()) for p in PdfReader(buffer).pages)
                if lido != trecho:
                    ruins += [(fonte, hex(ord(c))) for c in trecho if c not in lido]
        self.assertEqual(ruins, [])

    def test_a_fonte_e_embutida_e_o_pdf_nao_usa_as_fontes_padrao(self):
        leitor = PdfReader(io.BytesIO(dossie_pdf.gerar_pdf(self.modelo())))
        fontes = set()
        for pagina in leitor.pages:
            for ref in (pagina['/Resources'].get('/Font') or {}).values():
                fonte = ref.get_object()
                descendente = fonte['/DescendantFonts'][0].get_object() if '/DescendantFonts' in fonte else fonte
                if '/FontDescriptor' not in descendente:
                    continue  # a fonte padrão que o reportlab declara em toda página, sem desenhar nada com ela
                self.assertIn('/FontFile2', descendente['/FontDescriptor'].get_object(), 'a fonte está embutida')
                fontes.add(str(fonte['/BaseFont']).split('+')[-1])
        self.assertTrue(fontes and all(f.startswith('DejaVu') for f in fontes), fontes)
        for arquivo in ('LICENSE-DejaVu.txt', 'README.md', 'DejaVuSans.ttf'):
            self.assertTrue((dossie_pdf.FONTES / arquivo).is_file(), arquivo)
    def test_a_afirmacao_incompleta_aparece_com_o_que_falta(self):
        texto = limpo(texto_do_pdf(dossie_pdf.gerar_pdf(self.modelo())))
        self.assertIn(limpo('Incompleta: falta o tipo de enunciado.'), texto)
        self.assertIn(limpo('Incompleta: falta o registro do outro lado.'), texto)
        self.assertIn(limpo('Sem registro de busca do outro lado.'), texto)

    def test_fonte_protegida_sai_sem_nome_no_pdf(self):
        doc = __import__('caderno').documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001', 'documento_sha256': doc['sha256'],
                                      'tipo': 'fonte_protegida'}, CONTA)
        texto = texto_do_pdf(dossie_pdf.gerar_pdf(self.modelo()))
        self.assertNotIn(doc['nome_recebido'], texto)
        self.assertIn('Documento de fonte protegida D001', texto)
        self.assertIn('Apoiada em fonte protegida', texto)


class RecorteTest(Modelo):
    def test_o_recorte_entra_ao_lado_do_trecho_e_sem_ele_o_pdf_diz_que_nao_ha_imagem(self):
        modelo = self.com_pagina(self.modelo())
        e = modelo['afirmacoes'][0]['evidencias'][0]
        sem = PdfReader(io.BytesIO(dossie_pdf.gerar_pdf(modelo)))
        self.assertIn(limpo(dossie_pdf.INDISPONIVEL), limpo('\n'.join(p.extract_text() for p in sem.pages)))
        self.assertEqual(sum(len(p.images) for p in sem.pages), 0)
        chave = dossie_pdf.chave_do_recorte(e['documento_id'], 2, e['trecho'])
        com = PdfReader(io.BytesIO(dossie_pdf.gerar_pdf(modelo, {chave: png()})))
        self.assertGreaterEqual(sum(len(p.images) for p in com.pages), 1)

    def test_o_recorte_e_reduzido_a_900_px_de_largura_antes_de_embutir_e_o_que_ja_cabe_nao_muda(self):
        grande = png(tamanho=(2000, 1500))
        reduzido = dossie_pdf.reduzir_recorte(grande)
        self.assertEqual(Image.open(io.BytesIO(reduzido)).size, (900, 675), 'a proporção se mantém')
        pequeno = png(tamanho=(400, 120))
        self.assertEqual(dossie_pdf.reduzir_recorte(pequeno), pequeno)
        self.assertEqual(dossie_pdf.reduzir_recorte(b'nao e imagem'), b'nao e imagem')
        modelo = self.com_pagina(self.modelo())
        e = modelo['afirmacoes'][0]['evidencias'][0]
        chave = dossie_pdf.chave_do_recorte(e['documento_id'], 2, e['trecho'])
        leitor = PdfReader(io.BytesIO(dossie_pdf.gerar_pdf(modelo, {chave: grande})))
        imagens = [i for pagina in leitor.pages for i in pagina.images]
        self.assertTrue(imagens)
        self.assertLessEqual(max(Image.open(io.BytesIO(i.data)).width for i in imagens), 900)

    def test_a_chave_do_recorte_ignora_espacos(self):
        self.assertEqual(dossie_pdf.chave_do_recorte('D1', 2, ' a  b\n c '), dossie_pdf.chave_do_recorte('D1', 2, 'a b c'))
        self.assertNotEqual(dossie_pdf.chave_do_recorte('D1', 2, 'a'), dossie_pdf.chave_do_recorte('D1', 3, 'a'))

    def test_obter_recortes_chama_o_recortador_com_o_original_conferido_e_guarda_os_metadados(self):
        modelo = self.com_pagina(self.modelo())
        chamadas = []

        def recortador(pdf, pagina, trecho, **kw):
            chamadas.append((Path(pdf).name, pagina, trecho))
            return {'png': png(), 'achou': True, 'retangulo': [10, 20, 110, 80], 'pagina_largura': 595, 'pagina_altura': 842}

        recortes, meta = dossies.obter_recortes(self.root, 'alpha', modelo, recortador)
        self.assertEqual(chamadas[0][1:], (2, 'A fonte declara valor 12.'))
        self.assertTrue(chamadas[0][0].endswith('texto.txt'))
        self.assertEqual(len(chamadas), len({c[2] for c in chamadas}), 'o mesmo trecho não é recortado duas vezes')
        self.assertEqual((meta[0]['documento_id'], meta[0]['pagina_pdf'], meta[0]['achou'], meta[0]['retangulo']), ('D001', 2, True, [10, 20, 110, 80]))
        self.assertRegex(meta[0]['png_sha256'], r'^[a-f0-9]{64}$')
        self.assertEqual(len(recortes), len(meta))

    def test_original_que_mudou_impede_o_recorte_antes_de_chamar_o_recortador(self):
        import caderno
        modelo = self.com_pagina(self.modelo())
        origem, _ = caderno.contexto(self.root, 'alpha')
        doc = next(d for d in origem['manifesto']['documentos'] if d['id'] == 'D001')
        caminho = caderno._original(self.root, origem, 'D001', doc['sha256'])[0]
        caminho.write_bytes(caminho.read_bytes() + b'x')
        chamadas = []
        with self.assertRaises(ValueError):
            dossies.obter_recortes(self.root, 'alpha', modelo, lambda *a, **k: chamadas.append(a) or {'png': png()})
        self.assertEqual(chamadas, [])

    def test_sem_processo_isolado_o_dossie_sai_sem_imagem_e_nao_tenta_de_novo(self):
        modelo = self.com_pagina(self.modelo())
        chamadas = []

        def indisponivel(*a, **k):
            chamadas.append(a)
            raise ValueError('O recorte do original não está disponível neste ambiente.')

        recortes, meta = dossies.obter_recortes(self.root, 'alpha', modelo, indisponivel)
        self.assertEqual((recortes, meta, len(chamadas)), ({}, [], 1))
        self.assertEqual(dossies.obter_recortes(self.root, 'alpha', modelo, None), ({}, []))

    def test_erro_de_um_recorte_nao_derruba_os_outros(self):
        modelo = self.com_pagina(self.modelo())

        def com_erro(pdf, pagina, trecho, **kw):
            if 'valor 12' in trecho:
                raise ValueError('Página fora do PDF.')
            return {'png': png(), 'achou': False, 'retangulo': [0, 0, 595, 842]}

        recortes, meta = dossies.obter_recortes(self.root, 'alpha', modelo, com_erro)
        self.assertGreaterEqual(len(meta), 1)
        self.assertFalse(any('valor 12' in k[2] for k in recortes))

    def test_so_o_trecho_inteiro_achado_vira_imagem_o_resto_sai_sem_imagem_com_o_motivo(self):
        """Viga/000cc18: ``achado`` é "trecho" (achou verdadeiro), "so_inicio" ou "nenhum" (achou falso, PNG da página inteira): só o primeiro prova o trecho."""
        modelo = self.com_pagina(self.modelo())
        modelo['afirmacoes'] = modelo['afirmacoes'][:1]
        base = modelo['afirmacoes'][0]['evidencias'][0]
        modelo['afirmacoes'][0]['evidencias'] = [{**base, 'trecho': 'Trecho inteiro.'}, {**base, 'trecho': 'Trecho do começo.'}, {**base, 'trecho': 'Trecho que sumiu.'}]
        respostas = {'Trecho inteiro.': (True, 'trecho'), 'Trecho do começo.': (False, 'so_inicio'), 'Trecho que sumiu.': (False, 'nenhum')}

        def recortador(pdf, pagina, trecho, **kw):
            achou, achado = respostas[trecho]
            return {'png': png(), 'achou': achou, 'achado': achado, 'retangulo': [0, 0, 595, 842], 'pagina_largura': 595, 'pagina_altura': 842}

        recortes, meta = dossies.obter_recortes(self.root, 'alpha', modelo, recortador)
        self.assertEqual([k[2] for k in recortes], ['Trecho inteiro.'])
        self.assertEqual([(m['achou'], m.get('motivo'), m['png_sha256'] is None) for m in meta], [(True, None, False), (False, 'so_inicio', True), (False, 'nenhum', True)])
        c = dossies.contar_imagens(modelo, recortes, meta)
        self.assertEqual((c['com_imagem'], c['so_o_inicio'], c['nao_achado'], c['sem_o_recorte'], c['total']), (1, 1, 1, 0, 3))
        texto = dossies.declaracao_do_ocr(c)
        self.assertIn('Imagem do original: 1 de 3 trechos citados.', texto)
        self.assertIn('1 em que só o início do trecho foi achado na página; 1 em que o trecho não foi achado na página', texto)

    def test_o_servidor_pede_os_recortes_antes_e_a_geracao_os_acha_prontos_sem_chamar_o_recortador(self):
        modelo = self.com_pagina(self.modelo())
        chamadas = []

        def recortador(pdf, pagina, trecho, **kw):
            chamadas.append(trecho)
            return {'png': png(), 'achou': True, 'achado': 'trecho', 'retangulo': [0, 0, 1, 1]}

        pedidos = dossies.planejar_recortes(self.root, 'alpha', modelo)
        self.assertTrue(pedidos)
        self.assertTrue(all(set(p) == {'chave', 'cache', 'documento_id', 'pagina', 'trecho', 'caminho'} for p in pedidos))
        self.assertEqual(dossies.aquecer_recortes(pedidos, recortador), len(pedidos))
        pedidas = list(chamadas)
        self.assertEqual(dossies.aquecer_recortes(pedidos, recortador), 0, 'o que já está pronto não se pede de novo')
        recortes, meta = dossies.obter_recortes(self.root, 'alpha', modelo, recortador)
        self.assertEqual(chamadas, pedidas, 'a geração não chamou o recortador: usou o que estava pronto')
        self.assertEqual(len(recortes), len(pedidos))
        dossies.obter_recortes(self.root, 'alpha', modelo, recortador)
        self.assertEqual(len(chamadas), len(pedidas), 'a geração não retira do cache: a resposta é a mesma para quem pedir de novo')

    def test_o_que_nao_estava_pronto_sai_com_o_motivo_nao_pronto_e_a_geracao_assim_nao_vale_como_nada_mudou(self):
        """Coruja (R1 de 7b4a5d3): a geração só usa o cache; o que faltou é "nao_pronto", e a geração com falta não é reaproveitada."""
        modelo = self.com_pagina(self.modelo())
        recortes, meta = dossies.obter_recortes(self.root, 'alpha', modelo, lambda *a, **k: None, somente_cache=True)
        self.assertEqual(recortes, {})
        self.assertTrue(meta and all(m['motivo'] == 'nao_pronto' and m['png_sha256'] is None for m in meta))
        c = dossies.contar_imagens(modelo, recortes, meta)
        self.assertEqual((c['nao_pronto'], c['com_imagem']), (len(meta), 0))
        self.assertIn('cujo recorte ainda não estava pronto', dossies.declaracao_do_ocr(c))

    def test_a_geracao_com_recorte_nao_pronto_nao_e_devolvida_como_igual(self):
        from unittest.mock import patch
        corpo = {'caso': 'alpha', 'autor': 'x', 'texto_id': self.record['id']}
        # A geração recorta no preparar, com os pedidos que o planejar fez (_recortes_dos_pedidos).
        faltando = lambda pedidos, rec, somente_cache=False: ({}, [{'documento_id': 'D001', 'pagina_pdf': 1, 'trecho_sha256': 'a' * 64, 'achou': False, 'retangulo': None,
                                                                    'png_sha256': None, 'motivo': 'nao_pronto'}])
        pronto = lambda pedidos, rec, somente_cache=False: ({}, [])
        with patch.object(dossies, '_recortes_dos_pedidos', side_effect=faltando):
            primeira = dossies.gerar_interno(self.root, {**corpo, 'requisicao_id': uuid.uuid4().hex}, CONTA, AGORA, recortador='so_o_pronto')
        self.assertEqual(primeira['recortes_nao_prontos'], 1)
        with patch.object(dossies, '_recortes_dos_pedidos', side_effect=pronto):
            segunda = dossies.gerar_interno(self.root, {**corpo, 'requisicao_id': uuid.uuid4().hex}, CONTA, AGORA, recortador='so_o_pronto')
        self.assertNotEqual(segunda['id'], primeira['id'], 'sem mudança, mas a anterior saiu com recorte que faltou: gera outra')
        self.assertEqual((segunda['numero'], segunda['recortes_nao_prontos']), (2, 0))
        with patch.object(dossies, '_recortes_dos_pedidos', side_effect=pronto):
            terceira = dossies.gerar_interno(self.root, {**corpo, 'requisicao_id': uuid.uuid4().hex}, CONTA, AGORA, recortador='so_o_pronto')
        self.assertEqual(terceira['id'], segunda['id'], 'agora sim: nada mudou e a anterior estava completa')

    @staticmethod
    def png_de_15000_por_13000() -> bytes:
        """Um PNG válido no cabeçalho que declara 195 milhões de pixels (a bomba de descompressão), sem os pixels."""
        import struct
        import zlib

        def parte(tipo, dados):
            return struct.pack('>I', len(dados)) + tipo + dados + struct.pack('>I', zlib.crc32(tipo + dados))

        return (b'\x89PNG\r\n\x1a\n' + parte(b'IHDR', struct.pack('>IIBBBBB', 15000, 13000, 8, 2, 0, 0, 0)) + parte(b'IDAT', zlib.compress(b'\x00')) + parte(b'IEND', b''))

    def test_a_bomba_de_descompressao_vira_sem_imagem_com_o_motivo_e_o_dossie_sai(self):
        """Coruja (N1 de 62bf1c8): 15000x13000 levantava DecompressionBombError sem tratamento."""
        bomba = self.png_de_15000_por_13000()
        self.assertFalse(dossie_pdf.recorte_utilizavel(bomba))
        self.assertTrue(dossie_pdf.recorte_utilizavel(png()))
        self.assertFalse(dossie_pdf.recorte_utilizavel(b'nao e imagem'))
        self.assertEqual(dossie_pdf.reduzir_recorte(bomba), bomba)
        modelo = self.com_pagina(self.modelo())
        modelo['afirmacoes'] = modelo['afirmacoes'][:1]
        e = modelo['afirmacoes'][0]['evidencias'][0]
        chave = dossie_pdf.chave_do_recorte(e['documento_id'], 2, e['trecho'])
        texto = limpo(texto_do_pdf(dossie_pdf.gerar_pdf(modelo, {chave: bomba})))
        self.assertIn(limpo(dossie_pdf.INDISPONIVEL), texto)
        recortes, meta = dossies.obter_recortes(self.root, 'alpha', modelo, lambda *a, **k: {'png': bomba, 'achou': True, 'achado': 'trecho', 'retangulo': [0, 0, 1, 1]})
        self.assertEqual((recortes, [(m['motivo'], m['png_sha256']) for m in meta]), ({}, [('grande_demais', None)]))
        c = dossies.contar_imagens(modelo, recortes, meta)
        self.assertEqual((c['grande_demais'], c['com_imagem']), (1, 0))
        self.assertIn('1 com a imagem grande demais para o PDF', dossies.declaracao_do_ocr(c))

    def test_so_o_pronto_nunca_chama_o_recortador_nem_espera_vaga(self):
        """Coruja (N1 de 3559714): a geração, com a trava exclusiva, só usa o que foi pedido antes; o que faltou sai sem imagem."""
        modelo = self.com_pagina(self.modelo())
        chamadas = []

        def recortador(pdf, pagina, trecho, **kw):
            chamadas.append(trecho)
            return {'png': png(), 'achou': True, 'achado': 'trecho', 'retangulo': [0, 0, 1, 1]}

        vazio, meta_vazia = dossies.obter_recortes(self.root, 'alpha', modelo, recortador, somente_cache=True)
        self.assertEqual((vazio, {m['motivo'] for m in meta_vazia}), ({}, {'nao_pronto'}))
        self.assertEqual(chamadas, [])
        dossies.aquecer_recortes(dossies.planejar_recortes(self.root, 'alpha', modelo), recortador)
        pedidas = len(chamadas)
        recortes, meta = dossies.obter_recortes(self.root, 'alpha', modelo, recortador, somente_cache=True)
        self.assertTrue(recortes and meta)
        self.assertEqual(len(chamadas), pedidas, 'usou só o pronto')

    def test_a_rota_gera_so_com_o_pronto_e_o_recortador_nunca_roda_dentro_da_geracao(self):
        from unittest.mock import patch
        chamadas = []

        def recortador(pdf, pagina, trecho, **kw):
            chamadas.append(trecho)
            return {'png': png(), 'achou': True, 'achado': 'trecho', 'retangulo': [0, 0, 1, 1]}

        with patch.object(dossies, '_recortador_padrao', return_value=recortador):
            g = rotas_dossie.executar(self.root, 'dossie-gerar-interno', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': self.record['id'],
                                                                         'autor': 'x'}, CONTA)
        self.assertEqual(chamadas, [], 'a rota não pede recorte nenhum: o servidor já os pediu antes, sem trava')
        self.assertTrue(g['pdf_sha256'])

    def test_doze_geracoes_ao_mesmo_tempo_nao_passam_do_teto_de_recortes_simultaneos(self):
        """Coruja (B1 do f20f78f): cada recorte sobe um processo isolado; sem teto, doze gerações davam doze de uma vez."""
        import threading
        import time
        from unittest.mock import patch
        em_curso, maximo, trava = [0], [0], threading.Lock()

        def recortador(pdf, pagina, trecho, **kw):
            with trava:
                em_curso[0] += 1
                maximo[0] = max(maximo[0], em_curso[0])
            time.sleep(0.03)
            with trava:
                em_curso[0] -= 1
            return {'png': png(), 'achou': True, 'achado': 'trecho', 'retangulo': [0, 0, 1, 1]}

        def geracao(n):
            pedidos = [{'chave': ('D001', 1, f'{n}-{i}'), 'cache': (f'{n:02d}' * 32, 1, f'{n}-{i}'), 'documento_id': 'D001', 'pagina': 1, 'trecho': f'{n}-{i}',
                        'caminho': Path('/nao/lido')} for i in range(3)]
            dossies.aquecer_recortes(pedidos, recortador)

        with patch.object(dossies, '_VAGAS_DE_RECORTE', threading.BoundedSemaphore(2)):
            fios = [threading.Thread(target=geracao, args=(n,)) for n in range(12)]
            for fio in fios:
                fio.start()
            for fio in fios:
                fio.join(30)
        self.assertFalse(any(f.is_alive() for f in fios))
        self.assertEqual(em_curso[0], 0)
        self.assertGreaterEqual(maximo[0], 1)
        self.assertLessEqual(maximo[0], 2, 'nunca mais de duas chamadas ao mesmo tempo')

    def test_o_teto_de_recortes_simultaneos_vem_da_configuracao_com_limites(self):
        from unittest.mock import patch
        for valor, esperado in ((None, 2), ('', 2), ('4', 4), ('0', 1), ('99', 8), ('x', 2)):
            with self.subTest(valor=valor), patch.dict('os.environ', {'VLADO_RECORTES_SIMULTANEOS': valor} if valor is not None else {}, clear=False):
                if valor is None:
                    import os
                    os.environ.pop('VLADO_RECORTES_SIMULTANEOS', None)
                self.assertEqual(dossies._simultaneos(), esperado)

    def test_o_recortador_que_nao_sobe_vale_para_o_pedido_adiantado_e_nao_se_tenta_dentro_da_trava(self):
        modelo = self.com_pagina(self.modelo())
        chamadas = []

        def indisponivel(*a, **k):
            chamadas.append(a)
            raise ValueError('O recorte do original não está disponível neste ambiente.')

        pedidos = dossies.planejar_recortes(self.root, 'alpha', modelo)
        dossies.aquecer_recortes(pedidos, indisponivel)
        antes = len(chamadas)
        self.assertEqual(dossies.obter_recortes(self.root, 'alpha', modelo, indisponivel), ({}, []))
        self.assertEqual(len(chamadas), antes, 'a recusa já estava guardada')

    def test_planejar_recortes_da_rota_so_le_e_e_vazio_sem_recortador_ou_com_pedido_errado(self):
        from unittest.mock import patch
        self.assertEqual(rotas_dossie.planejar_recortes(self.root, {'caso': 'alpha', 'texto_id': self.record['id']}), [], 'sem o recortador do servidor')
        with patch.object(dossies, '_recortador_padrao', return_value=lambda *a, **k: None):
            self.assertEqual(rotas_dossie.planejar_recortes(self.root, {'caso': 'alpha', 'texto_id': 'x'}), [], 'o pedido errado é da operação, depois')
            self.assertEqual(rotas_dossie.planejar_recortes(self.root, 'nao-e-dict'), [])
            self.assertIsInstance(rotas_dossie.planejar_recortes(self.root, {'caso': 'alpha', 'texto_id': self.record['id']}), list)

    def test_documento_de_fonte_protegida_nunca_tem_recorte(self):
        import caderno
        doc = caderno.documentos(self.root, 'alpha')['documentos'][0]
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': 'D001', 'documento_sha256': doc['sha256'],
                                      'tipo': 'fonte_protegida'}, CONTA)
        modelo = self.com_pagina(self.modelo())
        chamadas = []
        dossies.obter_recortes(self.root, 'alpha', modelo, lambda *a, **k: chamadas.append(a) or {'png': png()})
        self.assertEqual(chamadas, [])

    def test_o_limite_de_recortes_por_dossie(self):
        modelo = self.com_pagina(self.modelo())
        base = modelo['afirmacoes'][0]['evidencias'][0]
        modelo['afirmacoes'][0]['evidencias'] = [{**base, 'trecho': f'Trecho número {n}.'} for n in range(dossies.LIMITE_DE_RECORTES + 20)]
        chamadas = []
        dossies.obter_recortes(self.root, 'alpha', modelo, lambda *a, **k: chamadas.append(a) or {'png': png()})
        self.assertLessEqual(len(chamadas), dossies.LIMITE_DE_RECORTES)


class DeclaracaoDoOcrTest(Modelo):
    def test_a_conta_das_imagens_sai_do_pacote_e_diz_por_que_as_outras_faltam(self):
        self.assertEqual(dossies.declaracao_do_ocr({'total': 0, 'com_imagem': 0, 'sem_pdf': 0, 'fonte_protegida': 0, 'sem_o_recorte': 0}),
                         'Páginas marcadas como OCR foram lidas por reconhecimento automático, sujeito a erro. Nenhum trecho de documento é citado neste dossiê.')
        texto = dossies.declaracao_do_ocr({'total': 9, 'com_imagem': 4, 'sem_pdf': 2, 'fonte_protegida': 1, 'sem_o_recorte': 2})
        self.assertIn('Imagem do original: 4 de 9 trechos citados.', texto)
        self.assertIn('2 de documento que não é PDF; 1 de fonte protegida (nunca têm imagem); 2 porque o recorte do original não estava disponível', texto)
        self.assertIn('Todos trazem a imagem do original.', dossies.declaracao_do_ocr({'total': 3, 'com_imagem': 3, 'sem_pdf': 0, 'fonte_protegida': 0, 'sem_o_recorte': 0}))
        self.assertNotIn('acompanha cada trecho', json.dumps(dossie.DECLARACOES_FIXAS))

    def test_contar_imagens_separa_formato_fonte_protegida_e_ambiente(self):
        modelo = self.com_pagina(self.modelo())
        e = modelo['afirmacoes'][0]['evidencias'][0]
        total = sum(1 for a in modelo['afirmacoes'] for x in a['evidencias'] if x.get('disponivel') and x.get('trecho'))
        sem = dossies.contar_imagens(modelo, {})
        self.assertEqual((sem['total'], sem['sem_o_recorte'], sem['com_imagem']), (total, total, 0), 'PDF sem recorte: ambiente')
        com = dossies.contar_imagens(modelo, {dossie_pdf.chave_do_recorte(e['documento_id'], 2, e['trecho']): png()})
        self.assertGreaterEqual(com['com_imagem'], 1)
        self.assertEqual(sum(com[k] for k in ('com_imagem', 'sem_pdf', 'fonte_protegida', 'sem_o_recorte')), total)
        e['documento']['rotulo'] = 'Documento de fonte protegida D001'
        self.assertGreaterEqual(dossies.contar_imagens(modelo, {})['fonte_protegida'], 1)

    def test_o_dossie_gerado_diz_zero_de_n_e_por_que_e_o_pdf_diz_o_mesmo_que_o_json(self):
        g = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA)
        z = zipfile.ZipFile(io.BytesIO(dossies.arquivo(self.root, 'alpha', g['id'], 'pacote')[0]))
        declaracao = next(d['texto'] for d in json.loads(z.read('dossie.json'))['declaracoes_fixas'] if d['codigo'] == 'ocr')
        self.assertRegex(declaracao, r'Imagem do original: 0 de \d+ trechos citados\. Sem imagem: \d+ de documento que não é PDF')
        self.assertNotIn('acompanha cada trecho', declaracao)
        self.assertIn(limpo(declaracao), limpo(texto_do_pdf(z.read('dossie.pdf'))))


class GeracaoComPdfTest(Modelo):
    def test_a_geracao_traz_o_pdf_no_pacote_no_registro_e_no_hashes(self):
        g = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA,
                                  recortador=None)
        conteudo = dossies.arquivo(self.root, 'alpha', g['id'], 'pacote')[0]
        z = zipfile.ZipFile(io.BytesIO(conteudo))
        pdf = z.read('dossie.pdf')
        self.assertEqual(g['pdf_sha256'], dossie_pacote.sha256_de(pdf))
        self.assertIn(f'{g["pdf_sha256"]}  dossie.pdf', z.read('hashes.txt').decode('utf-8'))
        self.assertEqual(dossies.arquivo(self.root, 'alpha', g['id'], 'pdf')[0], pdf)
        self.assertEqual(dossies.arquivo(self.root, 'alpha', g['id'], 'pdf')[2], 'application/pdf')
        j = json.loads(z.read('dossie.json'))
        self.assertEqual(j['pacote']['recortes'], [])
        self.assertIn('Dossiê de verificação · interno · versão 1', texto_do_pdf(pdf))

    def test_o_pdf_do_pacote_e_o_json_dele_dizem_o_mesmo(self):
        g = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA,
                                  recortador=None)
        z = zipfile.ZipFile(io.BytesIO(dossies.arquivo(self.root, 'alpha', g['id'], 'pacote')[0]))
        modelo, pdf = json.loads(z.read('dossie.json')), limpo(texto_do_pdf(z.read('dossie.pdf')))
        for a in modelo['afirmacoes']:
            for texto in (a['identificador'], a['rotulo_do_estado'], a['frase_da_mesa'] if not a['trecho_publicado'] else a['trecho_publicado']['texto']):
                self.assertIn(limpo(texto), pdf, texto)
            for e in a['evidencias']:
                self.assertIn(limpo(e['trecho']), pdf)
                self.assertIn(limpo(e['hash_do_original']), pdf)
        for d in modelo['declaracoes_fixas']:
            self.assertIn(limpo(d['texto']), pdf, d['codigo'])
        self.assertIn(limpo(modelo['geracao']['gerado_por']), pdf)
    def test_o_recortador_padrao_e_o_do_processo_isolado_e_a_mesa_nao_abre_pdf(self):
        """SEG-01: nenhum módulo do dossiê importa o PyMuPDF; o recorte vem de ``fila_extracao.recortar_pagina`` (processo isolado)."""
        for nome in ('dossie.py', 'dossies.py', 'dossie_pdf.py', 'dossie_pacote.py', 'rotas_dossie.py'):
            fonte = (SCRIPTS / nome).read_text(encoding='utf-8')
            self.assertIsNone(re.search(r'^\s*(import|from)\s+(fitz|pymupdf)\b', fonte, re.M | re.I), nome)
        import fila_extracao
        with patch.object(fila_extracao, 'recortar_pagina', create=True) as falso:
            falso.return_value = {'png': png(), 'achou': True, 'retangulo': [0, 0, 1, 1]}
            self.assertIs(dossies._recortador_padrao(), falso)

    def test_a_geracao_usa_o_recortador_injetado_e_registra_os_recortes_no_json(self):
        modelo_base = dossie.montar(self.root, 'alpha', self.record['id'], agora=AGORA)
        self.assertTrue(modelo_base['afirmacoes'])

        with patch.object(dossies, '_recortes_dos_pedidos', side_effect=lambda pedidos, rec, *a, **k: ({}, [{'documento_id': 'D001', 'pagina_pdf': 2, 'achou': True, 'retangulo': [1, 2, 3, 4],
                                                                                                      'png_sha256': 'c' * 64}])):
            g = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA)
        z = zipfile.ZipFile(io.BytesIO(dossies.arquivo(self.root, 'alpha', g['id'], 'pacote')[0]))
        self.assertEqual(json.loads(z.read('dossie.json'))['pacote']['recortes'][0]['png_sha256'], 'c' * 64)


class RotasPdfTest(Modelo):
    def test_a_rota_gera_com_pdf_e_a_lista_o_oferece(self):
        g = rotas_dossie.executar(self.root, 'dossie-gerar-interno', {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'texto_id': self.record['id'], 'autor': 'x'}, CONTA)
        self.assertIn('pdf', g['arquivos_para_baixar'])
        self.assertRegex(g['pdf_sha256'], r'^[a-f0-9]{64}$')


if __name__ == '__main__':
    unittest.main()
