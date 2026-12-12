"""A exportação da apuração inteira (PROD-08): o que entra no ZIP e o que fica de fora, a fonte protegida (P56), a rodada que não
estava concluída, o limite, o mesmo ZIP para os mesmos arquivos, e a rota (só o dono; o arquivo sai em blocos; o temporário some).

Só dados sintéticos; sem modelo e sem rede. A apuração é a dos testes do dossiê (três documentos, um texto da redação, a rodada R001
com os achados revisados), mais o que a exportação tem de levar e o que tem de deixar: uma conversa, uma rodada em andamento, uma
rodada e uma conversa na lixeira, outra apuração, rascunhos, a marca do exemplo, arquivos de apoio e o registro de gasto.
"""
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import uuid
import json
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autorizacao  # noqa: E402
import caderno  # noqa: E402
import cenario_redacoes as cenario  # noqa: E402  (módulo: os TestCase dele não são coletados de novo aqui)
import codex_apuracao  # noqa: E402
import comum  # noqa: E402
from comum import escrever_json  # noqa: E402
import dossie_pacote  # noqa: E402
import dossies  # noqa: E402
import exportar_caso  # noqa: E402
import fonte_protegida  # noqa: E402
import interface_pesquisa  # noqa: E402
import lixeira  # noqa: E402
import origens  # noqa: E402
import rotas_downloads  # noqa: E402
import test_dossies as base_dossies  # noqa: E402  (módulo, pelo mesmo motivo)
from test_dossie import CONTA  # noqa: E402

AGORA = datetime(2026, 12, 4, 15, 30, tzinfo=timezone.utc)
FIM = ['hashes.txt', 'leitura/caderno.md', 'manifesto_da_exportacao.json']
# O que nunca pode estar no ZIP, nem no nome de um arquivo nem no conteúdo.
SENTINELAS = ('conta-SEGREDO', 'thread-SEGREDO', 'turno-SEGREDO', 'modelo-SEGREDO', 'GASTO-SEGREDO', 'PERGUNTA-NA-LIXEIRA',
              'CONVERSA-NA-LIXEIRA', 'BETA-SEGREDO', 'RASCUNHO-SEGREDO', 'EXEMPLO-SEGREDO', 'ESTRANHO-SEGREDO', 'TRAVA-SEGREDO',
              'TEMPORARIO-SEGREDO', 'FECHO-SEGREDO', 'TMP-SEGREDO', 'SIGILO-SEGREDO', 'ETAPA-PELA-METADE')


def abrir(conteudo: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(conteudo)) as zip_:
        return {nome: zip_.read(nome) for nome in zip_.namelist()}


class Apuracao(base_dossies.Gerar):
    """A apuração sintética do dossiê, com o que a exportação tem de levar e o que tem de deixar."""

    def setUp(self):
        super().setUp()
        manifesto = caderno.contexto(self.root, 'alpha')[0]['manifesto']
        self.docs = {d['id']: d for d in manifesto['documentos']}
        self.nome = self.docs['D001']['nome_recebido']
        self.arquivo = Path(self.docs['D001']['arquivo']).name
        r001 = self.root / 'execucoes/alpha/R001'  # a pergunta dela fica como está: o dossiê confere o retrato da rodada
        escrever_json(r001 / 'saidas/codex_execucao.json', {'estado': 'concluido', 'conta': 'conta-SEGREDO'})
        escrever_json(r001 / 'saidas/api_uso_0001.json', {'custo': 'GASTO-SEGREDO'})
        self.c1 = self.conversa('alpha', f'Conversa sobre {self.nome}', ['R001', 'R002', 'R003'])
        self.rodada('R002', conversa=self.c1, pergunta=f'E o que mais diz {self.nome}?', concluida=False)
        self.rodada('R003', pergunta='PERGUNTA-NA-LIXEIRA', concluida=True)
        lixeira.adicionar(self.root, 'rodada', 'alpha', 'Rodada na lixeira', rodada='R003')
        self.c2 = self.conversa('alpha', 'CONVERSA-NA-LIXEIRA', [])
        lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa na lixeira', conversa=self.c2, rodadas=[])
        escrever_json(self.root / 'casos/beta/manifesto.json', {'titulo': 'BETA-SEGREDO'})
        self.rodada('R001', caso='beta', pergunta='BETA-SEGREDO', concluida=True)
        self.conversa('beta', 'BETA-SEGREDO', ['R001'])
        caso = self.root / 'casos/alpha'
        escrever_json(caso / 'rascunhos/conta-ana/rascunho.json', {'texto': 'RASCUNHO-SEGREDO'})
        escrever_json(caso / 'exemplo.json', {'marca': 'EXEMPLO-SEGREDO'})
        escrever_json(caso / 'estranho/coisa.json', {'texto': 'ESTRANHO-SEGREDO'})
        (caso / 'quadros/.trava').write_text('TRAVA-SEGREDO', encoding='utf-8')
        (caso / 'quadros/tmp0123456789ab').write_text('TEMPORARIO-SEGREDO', encoding='utf-8')
        escrever_json(caso / 'quadros/redacao/_ordem.fecho.json', {'x': 'FECHO-SEGREDO'})
        (caso / 'quadros/apagar.tmp').write_text('TMP-SEGREDO', encoding='utf-8')
        (caso / '.aviso_sigilo').write_text('SIGILO-SEGREDO', encoding='utf-8')
        escrever_json(self.root / 'ajustes/gasto_mensal.json', {'total': 'GASTO-SEGREDO'})

    def conversa(self, caso, titulo, rodadas, *, indexar=True):
        """Uma conversa parada, como o gerenciador a grava, com conta, fio e modelo que não podem sair. ``indexar=False``: uma conversa de
        antes do índice por apuração (sem a marca dela)."""
        identificador = uuid.uuid4().hex
        escrever_json(self.root / 'conversas' / identificador / 'conversa.json', {
            'id': identificador, 'caso': caso, 'titulo': titulo, 'corpus_id': f'{caso}_v1', 'criada_em_utc': '2026-12-04T10:00:00+00:00',
            'estado': 'pronto', 'thread_id': 'thread-SEGREDO', 'turn_id': 'turno-SEGREDO', 'rodadas': rodadas, 'modelo': 'modelo-SEGREDO',
            'dono': None, 'conta': 'conta-SEGREDO', 'criada_por': 'conta-SEGREDO', 'politica': 'read-only'})
        if indexar:
            codex_apuracao.indexar_conversa(self.root, caso, identificador)
        return identificador

    def rodada(self, rodada, *, caso='alpha', conversa=None, pergunta, concluida):
        pasta = self.root / 'execucoes' / caso / rodada
        escrever_json(pasta / 'registro.json', {'caso_id': caso, 'rodada': rodada, 'conversa': conversa})
        (pasta / '00_pergunta_original.md').write_bytes((pergunta + '\n').encode('utf-8'))  # bytes: o mesmo fim de linha em todo sistema
        (pasta / 'saidas').mkdir(parents=True, exist_ok=True)
        (pasta / 'saidas/04_evidencias_brutas.md').write_bytes((f'ETAPA-PELA-METADE de {rodada}\n' if not concluida else
                                                                f'Etapa de {rodada}: {pergunta}\n').encode('utf-8'))
        if concluida:
            escrever_json(pasta / 'saidas/codex_execucao.json', {'estado': 'concluido'})

    def proteger(self, documento='D001'):
        origens.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'documento_id': documento,
                                      'documento_sha256': self.docs[documento]['sha256'], 'tipo': 'fonte_protegida'}, CONTA)

    def exportar(self):
        destino = io.BytesIO()
        resumo = exportar_caso.montar(self.root, 'alpha', destino, agora=AGORA)
        return resumo, destino.getvalue()

    def manifesto(self, arquivos):
        return json.loads(arquivos['manifesto_da_exportacao.json'])

    def sem(self, arquivos, *textos):
        for texto in textos:
            for nome, conteudo in arquivos.items():
                with self.subTest(texto=texto, arquivo=nome):
                    self.assertNotIn(texto, nome)
                    self.assertNotIn(texto.encode('utf-8'), conteudo)


class ConteudoTest(Apuracao):
    def test_o_zip_confere_e_guarda_o_desenho_do_servidor(self):
        resumo, conteudo = self.exportar()
        self.assertEqual(resumo['nome'], 'apuracao_alpha_2026-12-04.zip')
        with zipfile.ZipFile(io.BytesIO(conteudo)) as zip_:
            nomes, infos = zip_.namelist(), zip_.infolist()
        self.assertEqual(nomes, sorted(nomes))
        self.assertEqual((nomes[0], nomes[-3:]), ('COMO_CONFERIR.txt', FIM))
        self.assertEqual({(i.date_time, i.external_attr) for i in infos}, {(dossie_pacote.DATA_FIXA, 0o644 << 16)})
        self.assertEqual(dossie_pacote.conferir_pacote(conteudo), {'conferidos': len(nomes) - 1, 'divergentes': [], 'ausentes': [],
                                                                    'sobrando': []})
        arquivos = abrir(conteudo)
        manifesto = self.manifesto(arquivos)
        self.assertEqual({a['caminho'] for a in manifesto['arquivos']}, set(nomes) - {'hashes.txt', 'manifesto_da_exportacao.json'})
        self.assertEqual((manifesto['caso'], manifesto['exportado_em_utc'], manifesto['alterados_pela_protecao']),
                         ('alpha', '2026-12-04T15:30:00+00:00', []))
        for doc in self.docs.values():  # cada original, como está no disco, e o hash confere com o do cadastro
            with self.subTest(documento=doc['id']):
                self.assertEqual(arquivos[doc['arquivo']], (self.root / doc['arquivo']).read_bytes())
                for derivado in doc.get('derivados') or []:
                    self.assertIn(derivado['arquivo'], arquivos)
        self.assertEqual(manifesto['nao_conferem_com_o_cadastro'], [])
        self.assertEqual(arquivos['casos/alpha/manifesto.json'], (self.root / 'casos/alpha/manifesto.json').read_bytes())
        self.assertTrue(any(n.startswith('casos/alpha/quadros/redacao/C') for n in nomes))
        self.assertIn(f'conversas/{self.c1}.json', arquivos)
        self.assertIn('Como conferir'.upper(), arquivos['COMO_CONFERIR.txt'].decode('utf-8'))

    def test_da_rodada_concluida_so_a_pergunta_as_etapas_os_achados_revisados_e_a_revisao_humana(self):
        (self.root / 'execucoes/alpha/R001/saidas/revisao_humana/r2/eventos').mkdir(parents=True)
        escrever_json(self.root / 'execucoes/alpha/R001/saidas/revisao_humana/r2/eventos/00000001_x.json', {'estado': 'pendente'})
        nomes = set(abrir(self.exportar()[1]))
        da_rodada = sorted(n.removeprefix('execucoes/alpha/R001/') for n in nomes if n.startswith('execucoes/alpha/R001/'))
        self.assertEqual(da_rodada, ['00_pergunta_original.md', 'saidas/04_evidencias_brutas.md', 'saidas/05_cruzamentos_brutos.md',
                                     'saidas/06_revisao_assistida.md', 'saidas/07_achados_revisados.md', 'saidas/08_briefing.md',
                                     'saidas/achados/revisoes/r1/manifesto.json', 'saidas/achados/revisoes/r1/registros.json',
                                     'saidas/achados/revisoes/r2/manifesto.json', 'saidas/achados/revisoes/r2/registros.json',
                                     'saidas/revisao_humana/r2/eventos/00000001_x.json'])
        self.assertFalse([n for n in nomes if n.startswith('execucoes/') and not n.startswith('execucoes/alpha/R001/')])

    def test_o_que_nunca_entra(self):
        arquivos = abrir(self.exportar()[1])
        self.sem(arquivos, *SENTINELAS, self.c2, 'R003')
        internos = ('/entradas/', '/indice/', '/indices/', '/operacoes/', 'consultas_sqlite', 'codex_execucao', 'api_uso',
                    'registro.json', 'snapshot.json', '.sqlite')
        self.assertFalse([n for n in arquivos if n.startswith('execucoes/') and any(i in n for i in internos)])
        manifesto = self.manifesto(arquivos)
        fora = {(f.get('caminho'), f['motivo']) for f in manifesto['nao_incluidos']}
        self.assertLessEqual({('casos/alpha/rascunhos', 'rascunhos_de_conta'), ('casos/alpha/exemplo.json', 'marca_do_exemplo'),
                              ('casos/alpha/estranho', 'fora_do_que_se_exporta'), (None, 'rodada_nao_concluida')}, fora)
        self.assertFalse([n for n in arquivos if n.startswith(('casos/beta', 'execucoes/beta'))])
        self.assertEqual(manifesto['sempre_de_fora'], list(exportar_caso.SEMPRE_DE_FORA))

    def test_a_rodada_nao_concluida_fica_de_fora_e_a_pergunta_dela_na_conversa(self):
        arquivos = abrir(self.exportar()[1])
        self.assertFalse([n for n in arquivos if n.startswith('execucoes/alpha/R002')])
        self.assertIn({'rodada': 'R002', 'motivo': 'rodada_nao_concluida', 'texto': exportar_caso.NAO_CONCLUIDA},
                      self.manifesto(arquivos)['nao_incluidos'])
        resumo = json.loads(arquivos[f'conversas/{self.c1}.json'])
        self.assertEqual(set(resumo), {'id', 'titulo', 'criada_em_utc', 'perguntas'})
        self.assertEqual([p['rodada'] for p in resumo['perguntas']], ['R001', 'R002'])  # a R003 está na lixeira
        self.assertEqual(resumo['perguntas'][1]['pergunta'], f'E o que mais diz {self.nome}?\n')
        self.assertEqual([n for n in arquivos if n.startswith('conversas/')], [f'conversas/{self.c1}.json'])

    def test_a_rodada_que_recomeca_no_meio_nao_entra_pela_metade(self):
        original, vistas = exportar_caso._concluida, []

        def recomecou(pasta):
            vistas.append(pasta.name)
            return None if vistas.count('R001') > 1 else original(pasta)  # o registro final saiu do lugar depois de planejar

        with mock.patch.object(exportar_caso, '_concluida', side_effect=recomecou):
            conteudo = self.exportar()[1]
        arquivos = abrir(conteudo)
        self.assertEqual(vistas, ['R001', 'R002', 'R001'])  # planejou as duas; ao ler, conferiu de novo a concluída
        self.assertFalse([n for n in arquivos if n.startswith('execucoes/')])
        self.assertIn({'rodada': 'R001', 'motivo': 'rodada_recomecou', 'texto': exportar_caso.RECOMECOU},
                      self.manifesto(arquivos)['nao_incluidos'])
        self.assertEqual(dossie_pacote.conferir_pacote(conteudo)['divergentes'], [])

    def test_o_mesmo_zip_para_os_mesmos_arquivos(self):
        self.assertEqual(self.exportar()[1], self.exportar()[1])

    def test_acima_do_limite_recusa_antes_de_escrever(self):
        destino = io.BytesIO()
        with mock.patch.object(exportar_caso, 'LIMITE', 10_000), self.assertRaisesRegex(ValueError, '512 MB.*administrador'):
            exportar_caso.montar(self.root, 'alpha', destino, agora=AGORA)
        self.assertEqual(destino.getvalue(), b'')

    def test_no_modo_local_quem_opera_exporta(self):
        acesso = autorizacao.conferir(self.root, 'local', {'casos': None}, 'apuracao-exportar-inteira', {'caso': 'alpha'})
        self.assertEqual(acesso[0], 'apuracao-exportar-inteira')


class ConversaDanificadaTest(Apuracao):
    """Achado da Lume no navegador (59c55adc): sem o índice das conversas completo (sem ``conversas/.por_caso/.completo``), UMA conversa
    zerada e sem cópia derrubava «Baixar a apuração inteira» de qualquer apuração com «Conversa ilegível» (de
    ``codex_apuracao._indexar_antigas``). Decidido pelo Maestro: a danificada fica de fora, no manifesto com o motivo, e o resto sai.
    E a exportação só lê: não completa o índice."""

    def zerar(self, identificador):
        """O que a queda de energia deixa (03/12): o conversa.json só com zeros, e nenhuma cópia de fecho."""
        caminho = self.root / 'conversas' / identificador / 'conversa.json'
        caminho.write_bytes(bytes(caminho.stat().st_size))
        self.assertFalse(comum.copia_de_fecho(caminho).exists())
        with self.assertRaises(comum.Danificado):
            codex_apuracao.ler_conversa(caminho.parent)

    def indice(self):
        pasta = codex_apuracao._pasta_do_indice(self.root)
        return sorted(p.relative_to(pasta).as_posix() for p in pasta.rglob('*'))

    def exportar_so_lendo(self):
        """A exportação, conferindo que o índice ficou como estava (sem ``.completo`` e sem marca nova)."""
        antes = self.indice()
        self.assertNotIn('.completo', antes)
        resumo, conteudo = self.exportar()
        self.assertEqual(self.indice(), antes, 'a exportação só lê: o índice não se completa nela')
        self.assertEqual(dossie_pacote.conferir_pacote(conteudo)['divergentes'], [])
        arquivos = abrir(conteudo)
        self.sem(arquivos, *SENTINELAS)
        return arquivos, self.manifesto(arquivos)['nao_incluidos']

    def test_a_cena_sem_o_indice_completo_a_zerada_desta_apuracao_fica_de_fora_e_o_resto_sai(self):
        zerada = self.conversa('alpha', 'Conversa que a queda zerou', ['R001'])
        self.zerar(zerada)
        with self.assertRaisesRegex(ValueError, 'Conversa ilegível'):  # a cena: era isto que derrubava a exportação
            codex_apuracao._indexar_antigas(self.root)
        arquivos, fora = self.exportar_so_lendo()
        self.assertEqual([n for n in arquivos if n.startswith('conversas/')], [f'conversas/{self.c1}.json'])
        self.assertIn({'conversa': zerada, 'motivo': 'conversa_ilegivel', 'texto': exportar_caso.CONVERSA_ILEGIVEL}, fora)
        self.assertNotIn('conversa_ilegivel_sem_apuracao', {f['motivo'] for f in fora})
        self.assertIn('casos/alpha/manifesto.json', arquivos)  # o resto sai
        self.assertTrue([n for n in arquivos if n.startswith('execucoes/alpha/R001/')])

    def test_a_zerada_de_outra_apuracao_nao_derruba_nem_aparece(self):
        zerada = self.conversa('beta', 'BETA-SEGREDO', [])
        self.zerar(zerada)
        arquivos, fora = self.exportar_so_lendo()
        self.assertIn(f'conversas/{self.c1}.json', arquivos)
        self.assertNotIn(zerada, json.dumps(fora))
        self.assertEqual({f['motivo'] for f in fora} & {'conversa_ilegivel', 'conversa_ilegivel_sem_apuracao'}, set())

    def test_as_antigas_sem_marca_desta_apuracao_entram_e_a_ilegivel_sem_marca_e_contada(self):
        antiga = self.conversa('alpha', 'Conversa de antes do índice', ['R001'], indexar=False)
        self.conversa('beta', 'BETA-SEGREDO', ['R001'], indexar=False)
        sem_marca = self.conversa('beta', 'BETA-SEGREDO', [], indexar=False)
        self.zerar(sem_marca)
        arquivos, fora = self.exportar_so_lendo()
        self.assertEqual(sorted(n for n in arquivos if n.startswith('conversas/')),
                         sorted([f'conversas/{self.c1}.json', f'conversas/{antiga}.json']))
        self.assertIn({'motivo': 'conversa_ilegivel_sem_apuracao', 'quantidade': 1, 'texto': exportar_caso.SEM_APURACAO}, fora)
        self.assertNotIn(sem_marca, json.dumps(fora), 'a de apuração desconhecida é contada, não citada')

    def test_a_ilegivel_sem_marca_na_lixeira_desta_apuracao_nao_e_contada(self):
        sem_marca = self.conversa('alpha', 'CONVERSA-NA-LIXEIRA', [], indexar=False)
        lixeira.adicionar(self.root, 'conversa', 'alpha', 'Conversa na lixeira', conversa=sem_marca, rodadas=[])
        self.zerar(sem_marca)
        fora = self.exportar_so_lendo()[1]
        self.assertNotIn('conversa_ilegivel_sem_apuracao', {f['motivo'] for f in fora})

    def test_com_o_indice_completo_vale_so_o_indice(self):
        pasta = codex_apuracao._pasta_do_indice(self.root)
        self.conversa('alpha', 'Sem marca com o índice completo', [], indexar=False)
        self.zerar(self.conversa('beta', 'BETA-SEGREDO', [], indexar=False))
        (pasta / '.completo').touch()
        with mock.patch.object(exportar_caso, '_antigas', side_effect=AssertionError('com o índice completo, nada se varre')):
            arquivos = abrir(self.exportar()[1])
        self.assertEqual([n for n in arquivos if n.startswith('conversas/')], [f'conversas/{self.c1}.json'])

    def test_a_pasta_da_conversa_virada_ligacao_para_fora_fica_de_fora(self):
        original = exportar_caso.dentro

        def dentro(root, relativo):
            if relativo == f'conversas/{self.c1}':
                raise ValueError('Caminho nao relativo ao projeto')  # o que comum.dentro diz da ligação que sai da instalação
            return original(root, relativo)

        with mock.patch.object(exportar_caso, 'dentro', side_effect=dentro):
            fora = self.exportar_so_lendo()[1]
        self.assertIn({'conversa': self.c1, 'motivo': 'conversa_ilegivel', 'texto': exportar_caso.CONVERSA_ILEGIVEL}, fora)


class FonteProtegidaTest(Apuracao):
    def test_o_nome_protegido_nao_aparece_em_lugar_nenhum_e_o_original_fica_de_fora(self):
        self.rodada('R004', pergunta=f'O que diz {self.nome} sobre a obra?', concluida=True)  # uma rodada concluída que cita o nome
        evento = self.root / 'execucoes/alpha/R004/saidas/revisao_humana/r1/eventos/00000001_x.json'
        escrever_json(evento, {'observacao': f'Conferido em {self.arquivo}', 'responsavel': 'Ana Lima'})
        self.proteger()
        conteudo = self.exportar()[1]
        arquivos = abrir(conteudo)
        self.sem(arquivos, self.nome, self.arquivo)
        doc = self.docs['D001']
        self.assertNotIn(doc['arquivo'], arquivos)
        self.assertFalse([d for d in doc.get('derivados') or [] if d['arquivo'] in arquivos])
        manifesto = self.manifesto(arquivos)
        self.assertIn({'documento_id': 'D001', 'motivo': 'fonte_protegida', 'texto': exportar_caso.PROTEGIDO}, manifesto['nao_incluidos'])
        rotulo = fonte_protegida.rotulo('D001')
        self.assertIn('casos/alpha/manifesto.json', manifesto['alterados_pela_protecao'])
        self.assertIn(rotulo, arquivos['casos/alpha/manifesto.json'].decode('utf-8'))
        r004 = 'execucoes/alpha/R004/'
        for nome in ('00_pergunta_original.md', 'saidas/04_evidencias_brutas.md', 'saidas/revisao_humana/r1/eventos/00000001_x.json'):
            with self.subTest(arquivo=nome):
                self.assertIn(r004 + nome, manifesto['alterados_pela_protecao'])
        self.assertEqual(arquivos[r004 + '00_pergunta_original.md'].decode('utf-8'), f'O que diz {rotulo} sobre a obra?\n')
        self.assertEqual(json.loads(arquivos[r004 + 'saidas/revisao_humana/r1/eventos/00000001_x.json'])['observacao'],
                         'Conferido em D001')  # o nome do arquivo vira o identificador
        resumo = json.loads(arquivos[f'conversas/{self.c1}.json'])
        self.assertEqual(resumo['titulo'], f'Conversa sobre {rotulo}')
        self.assertEqual(resumo['perguntas'][1]['pergunta'], f'E o que mais diz {rotulo}?\n')
        for outro in ('D002', 'D003'):  # os outros documentos entram, como estão
            self.assertEqual(arquivos[self.docs[outro]['arquivo']], (self.root / self.docs[outro]['arquivo']).read_bytes())
        self.assertNotIn('casos/alpha/quadros/redacao/_ordem.json', manifesto['alterados_pela_protecao'])  # o que não cita fica igual
        self.assertEqual(dossie_pacote.conferir_pacote(conteudo)['divergentes'], [])

    def test_o_que_a_troca_nao_alcanca_fica_de_fora(self):
        self.proteger()
        quadros = self.root / 'casos/alpha/quadros'
        escrever_json(quadros / 'na_chave.json', {self.nome: 'o nome numa chave não se troca'})
        (quadros / 'quebrado.json').write_bytes(b'{"titulo": "' + self.nome.encode('utf-8') + b'"')
        (quadros / 'latin1.md').write_bytes(('Nota sobre ' + self.nome + ' e ação').encode('latin-1'))
        (quadros / 'escapado.json').write_text(json.dumps({'nome': self.nome + ' (ç)'}, ensure_ascii=True), encoding='utf-8')
        arquivos = abrir(self.exportar()[1])
        self.sem(arquivos, self.nome)
        fora = {f.get('caminho'): f['motivo'] for f in self.manifesto(arquivos)['nao_incluidos']}
        for nome in ('na_chave.json', 'quebrado.json', 'latin1.md'):
            self.assertEqual(fora.get(f'casos/alpha/quadros/{nome}'), 'texto_que_nao_se_le', nome)
        self.assertEqual(json.loads(arquivos['casos/alpha/quadros/escapado.json']), {'nome': fonte_protegida.rotulo('D001') + ' (ç)'})

    def test_sem_fonte_protegida_o_texto_quebrado_vai_como_esta(self):
        (self.root / 'casos/alpha/quadros/quebrado.json').write_bytes(b'{"sem": "fim"')
        arquivos = abrir(self.exportar()[1])
        self.assertEqual(arquivos['casos/alpha/quadros/quebrado.json'], b'{"sem": "fim"')

    def test_o_trocador_e_o_ocultar_dao_o_mesmo(self):
        self.proteger()
        trocar = fonte_protegida.Trocador(self.root, 'alpha')
        valores = (caderno.contexto(self.root, 'alpha')[0]['manifesto'], f'Leia {self.arquivo} e {self.nome}.', [self.nome, {'a': (1, self.nome)}])
        for valor in valores:
            self.assertEqual(trocar(valor), fonte_protegida.ocultar(self.root, 'alpha', valor))
        self.assertEqual(trocar.protegidos, fonte_protegida.protegidos(self.root, 'alpha'))
        self.assertFalse(trocar.restou(trocar(f'Leia {self.arquivo} e {self.nome}.')))
        self.assertTrue(trocar.restou(json.dumps({self.nome: 1})))
        palavra = fonte_protegida.Trocador.__new__(fonte_protegida.Trocador)  # o nome recebido dentro do próprio rótulo
        palavra.protegidos, palavra.pares = frozenset({'D001'}), (('fonte', fonte_protegida.rotulo('D001')),)
        self.assertFalse(palavra.restou(palavra('a fonte disse')))
        self.assertTrue(palavra.restou('{"fonte": 1}'))


class DossieTest(Apuracao):
    def test_os_arquivos_da_geracao_entram_e_a_retirada_fica_de_fora(self):
        geracao = self.gerar()
        pasta = f'casos/alpha/dossies/{geracao["id"]}'
        arquivos = abrir(self.exportar()[1])
        self.assertEqual(arquivos[f'{pasta}/pacote.zip'], (self.root / pasta / 'pacote.zip').read_bytes())
        self.assertIn(f'{pasta}/dossie.json', arquivos)
        exposto = dossies.listar(self.root, 'alpha')['geracoes'][0]['documentos_expostos'][0]
        self.proteger(exposto)
        arquivos = abrir(self.exportar()[1])
        self.assertFalse([n for n in arquivos if n.startswith(pasta)])
        self.assertIn({'dossie': geracao['id'], 'motivo': 'dossie_retirado', 'texto': dossies.MOTIVO_DA_RETIRADA},
                      self.manifesto(arquivos)['nao_incluidos'])

    def test_o_binario_que_nao_confere_com_o_registro_fica_de_fora(self):
        geracao = self.gerar()
        (self.root / f'casos/alpha/dossies/{geracao["id"]}/pacote.zip').write_bytes(b'trocado')
        arquivos = abrir(self.exportar()[1])
        self.assertNotIn(f'casos/alpha/dossies/{geracao["id"]}/pacote.zip', arquivos)
        self.assertIn('dossie_nao_confere', {f['motivo'] for f in self.manifesto(arquivos)['nao_incluidos']})


class LigacaoTest(Apuracao):
    def test_ligacao_para_fora_da_apuracao_nao_e_seguida(self):
        fora = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, fora, True)
        escrever_json(fora / 'alheio.json', {'texto': 'LIGACAO-SEGREDO'})
        ligacao = self.root / 'casos/alpha/quadros/ligacao'
        try:
            os.symlink(fora, ligacao, target_is_directory=True)
        except OSError:
            if os.name != 'nt':
                self.skipTest('sem permissão para criar ligação simbólica')
            import _winapi  # a junção do Windows não pede privilégio
            _winapi.CreateJunction(str(fora), str(ligacao))
        self.addCleanup(lambda: os.rmdir(ligacao) if os.name == 'nt' and ligacao.exists() else None)
        self.sem(abrir(self.exportar()[1]), 'LIGACAO-SEGREDO', 'ligacao')


class VagaTest(unittest.TestCase):
    """B1 da Coruja no 20577e64: no máximo ``VAGAS`` exportações ao mesmo tempo nesta Mesa; a seguinte é recusada na hora."""

    def test_a_terceira_e_recusada_na_hora_e_a_vaga_volta_tambem_depois_de_erro(self):
        self.assertEqual(exportar_caso.VAGAS, 2)
        with exportar_caso.vaga(), exportar_caso.vaga():
            inicio = time.monotonic()
            with self.assertRaises(ValueError) as erro, exportar_caso.vaga():
                pass
            self.assertLess(time.monotonic() - inicio, 0.5)  # não espera a vaga
            self.assertEqual(str(erro.exception), exportar_caso.SEM_VAGA)
        with self.assertRaises(RuntimeError), exportar_caso.vaga(), exportar_caso.vaga():
            raise RuntimeError('a montagem caiu')
        with exportar_caso.vaga(), exportar_caso.vaga():  # as duas voltaram
            pass

    def test_os_pedacos_sao_o_arquivo_inteiro_do_comeco_em_blocos(self):
        conteudo = os.urandom(exportar_caso.BLOCO * 2 + 7)
        with tempfile.TemporaryFile() as arquivo:
            arquivo.write(conteudo)  # a posição fica no fim, como depois de montar
            blocos = list(exportar_caso.pedacos(arquivo))
        self.assertEqual([len(b) for b in blocos], [exportar_caso.BLOCO, exportar_caso.BLOCO, 7])
        self.assertEqual(b''.join(blocos), conteudo)


class RotaTest(cenario.DuasRedacoes):
    """Pelo servidor, com as duas redações: só o dono baixa, o ZIP sai inteiro e nada da outra redação entra."""

    def vagas_de_volta(self):
        """Espera o servidor terminar o pedido anterior (o cliente acaba de ler antes de ele registrar o envio e soltar a vaga) e confere
        que as duas vagas voltaram: o teste seguinte não vê o fim do pedido deste."""
        prazo = time.monotonic() + 10
        while True:
            tomadas = [exportar_caso._VAGAS.acquire(blocking=False) for _ in range(exportar_caso.VAGAS)]
            for tomada in filter(None, tomadas):
                exportar_caso._VAGAS.release()
            if all(tomadas) or time.monotonic() > prazo:
                break
            time.sleep(0.02)
        self.assertTrue(all(tomadas), 'a vaga não voltou')

    def test_so_o_dono_baixa_e_o_zip_sai_inteiro(self):
        criados, auditados, original = [], [], tempfile.TemporaryFile

        def temporario(*args, **kwargs):
            criados.append(original(*args, **kwargs))
            return criados[-1]

        def auditar(handler, resultado, tamanho=None):
            auditados.append((resultado, tamanho))

        with mock.patch.object(rotas_downloads.tempfile, 'TemporaryFile', side_effect=temporario), \
                mock.patch.object(interface_pesquisa.Handler, '_auditar_download', auditar):
            cookie, csrf = self.sessoes['dono']
            status, cabecalhos, corpo = self.pedir('POST', '/api/apuracao-exportar-inteira', json.dumps({'caso': 'alpha'}), {
                'Content-Type': 'application/json', 'Cookie': cookie, 'X-Session-Token': csrf, 'Origin': cenario.ORIGEM})
            prazo = time.monotonic() + 10  # o cliente acaba de ler antes de o servidor registrar o envio e fechar o temporário
            while time.monotonic() < prazo and not (auditados and all(arquivo.closed for arquivo in criados)):
                time.sleep(0.02)
        self.assertEqual(status, 200, corpo[:300])
        self.assertEqual(cabecalhos['Content-Type'], 'application/zip')
        self.assertRegex(cabecalhos['Content-Disposition'], r'^attachment; filename="apuracao_alpha_\d{4}-\d{2}-\d{2}\.zip"$')
        self.assertEqual(int(cabecalhos['Content-Length']), len(corpo))
        self.assertEqual(auditados, [('ok', len(corpo))])
        self.assertTrue(criados and all(arquivo.closed for arquivo in criados))  # o temporário fechou (e some ao fechar)
        self.assertEqual(dossie_pacote.conferir_pacote(corpo)['divergentes'], [])
        arquivos = abrir(corpo)
        self.assertFalse([n for n in arquivos if not n.startswith(('casos/alpha/', 'execucoes/alpha/', 'conversas/'))
                          and n not in ('COMO_CONFERIR.txt', *FIM)])
        for sentinela in self.sentinelas:
            for nome, conteudo in arquivos.items():
                with self.subTest(sentinela=sentinela, arquivo=nome):
                    self.assertNotIn(str(sentinela).encode('utf-8'), conteudo)
        self.assertEqual({n for n in arquivos if n.startswith('conversas/')},
                         {f'conversas/{self.conversas[c]}.json' for c in self.conversas if c[1] == 'alpha'})
        self.vagas_de_volta()

    def test_sem_vaga_a_rota_recusa_na_hora_sem_montar_e_com_a_vaga_de_volta_baixa(self):
        """B1 da Coruja no 20577e64: com as vagas tomadas, o dono ouve a recusa com a frase própria, e nenhum temporário é aberto."""
        criados, original = [], tempfile.TemporaryFile

        def temporario(*args, **kwargs):
            criados.append(original(*args, **kwargs))
            return criados[-1]
        with mock.patch.object(rotas_downloads.tempfile, 'TemporaryFile', side_effect=temporario):
            with exportar_caso.vaga(), exportar_caso.vaga():  # duas exportações em andamento
                status, corpo, bruto = self.post('dono', 'apuracao-exportar-inteira', {'caso': 'alpha'})
            self.assertEqual((status, corpo.get('erro'), corpo.get('codigo')), (400, exportar_caso.SEM_VAGA, 'apuracao_inteira_sem_vaga'))
            self.assertEqual(criados, [])
            status, _, bruto = self.post('dono', 'apuracao-exportar-inteira', {'caso': 'alpha'})
        self.assertEqual((status, bruto[:2]), (200, b'PK'))
        self.vagas_de_volta()

    def test_o_cliente_que_para_de_ler_e_envio_interrompido_e_nao_falha_interna(self):
        """R1 da Coruja no 20577e64: o envio vai pelo ``_send_pedacos``; o cliente que para de ler até o tempo do socket acabar fica
        «interrompido» na auditoria, sem linha de falha interna no log, e o temporário fecha e a vaga volta."""
        grande = self.root / 'casos' / 'alpha' / 'quadros' / 'grande.bin'
        grande.parent.mkdir(parents=True, exist_ok=True)
        grande.write_bytes(os.urandom(20 * 1024 * 1024))  # não comprime: o ZIP passa de 20 MB, mais do que cabe nos buffers
        self.addCleanup(grande.unlink)
        auditados, falhas, criados, original = [], [], [], tempfile.TemporaryFile

        def temporario(*args, **kwargs):
            criados.append(original(*args, **kwargs))
            return criados[-1]

        def auditar(handler, resultado, tamanho=None):
            auditados.append((resultado, tamanho))
        cookie, csrf = self.sessoes['dono']
        corpo = json.dumps({'caso': 'alpha'}).encode()
        cabecalhos = {'Content-Type': 'application/json', 'Cookie': cookie, 'X-Session-Token': csrf, 'Origin': cenario.ORIGEM}
        pedido = ('POST /api/apuracao-exportar-inteira HTTP/1.1\r\nHost: vlado.test\r\n'
                  + ''.join(f'{k}: {v}\r\n' for k, v in cabecalhos.items()) + f'Content-Length: {len(corpo)}\r\n\r\n').encode() + corpo
        with mock.patch.object(interface_pesquisa.Handler, 'timeout', 1), \
                mock.patch.object(rotas_downloads.tempfile, 'TemporaryFile', side_effect=temporario), \
                mock.patch.object(interface_pesquisa.Handler, '_auditar_download', auditar), \
                mock.patch.object(interface_pesquisa, 'falha_interna', side_effect=lambda op, exc: falhas.append((op, type(exc).__name__)) or 'ref'):
            with socket.socket() as cliente:
                cliente.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                cliente.settimeout(30)
                cliente.connect(('127.0.0.1', self.server.server_port))
                cliente.sendall(pedido)
                self.assertTrue(cliente.recv(600).startswith(b'HTTP/1.'))
                prazo = time.monotonic() + 30  # o cliente não lê mais nada
                while time.monotonic() < prazo and not (auditados and all(a.closed for a in criados)):
                    time.sleep(0.05)
        self.assertEqual(falhas, [])
        self.assertEqual(len(auditados), 1, auditados)
        self.assertEqual(auditados[0][0], 'interrompido')
        self.assertLess(auditados[0][1], 20 * 1024 * 1024)
        self.assertTrue(criados and all(a.closed for a in criados))
        self.vagas_de_volta()

    def test_os_outros_papeis_e_a_outra_redacao_sao_recusados(self):
        for quem in ('editor', 'reporter', 'leitor', 'convidado', 'dono_b', 'reporter_b'):
            with self.subTest(quem=quem):
                status, corpo, bruto = self.post(quem, 'apuracao-exportar-inteira', {'caso': 'alpha'})
                self.assertIn(status, (400, 403, 404), bruto[:200])
                self.assertNotEqual(bruto[:2], b'PK')
        status, corpo, bruto = self.post('dono', 'apuracao-exportar-inteira', {'caso': 'beta'})
        self.assertIn(status, (400, 403, 404), bruto[:200])
        status, corpo, _ = self.post('dono', 'apuracao-exportar-inteira', {'caso': 'alpha', 'caminho': '../segredos'})
        self.assertEqual((status, corpo.get('erro')), (400, 'Campos inválidos no pedido da exportação da apuração.'))


if __name__ == '__main__':
    unittest.main()
