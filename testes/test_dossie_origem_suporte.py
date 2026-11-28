"""Dossiê de verificação, D2 (Coruja): separar o que a IA disse do que uma pessoa decidiu.

Ao ligar uma evidência no texto (redacao-vincular) fica gravado o que a revisão da IA dizia e o que a pessoa mudou; quem ligou e quando vêm do
histórico. O dossiê diz, por evidência: "da IA, aceito por X", "da IA, alterado por X", "escolhido por X" ou "origem não registrada" (vínculo
antigo, sem inventar). Com um pedido de ajuste aberto, a decisão da pessoa prevalece e a conta automática aparece como "a IA disse". Sem modelo e
sem rede.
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
import dossies
from test_dossie import Base, CONTA
from test_dossie_pdf import limpo, texto_do_pdf

EDITORA = {'id': 'conta-eda', 'nome': 'Eda Editora'}
AGORA = datetime(2026, 11, 29, 15, 0, 0, tzinfo=timezone.utc)


class Fixo(Base):
    def humana(self):
        docs = caderno.documentos(self.root, 'alpha')
        nota = caderno.salvar(self.root, {
            'caso': 'alpha', 'origem_id': docs['origem_id'], 'documento_id': 'D001', 'documento_sha256': docs['documentos'][0]['sha256'], 'pagina_pdf': None,
            'localizador': 'Linha 1', 'trecho': 'A fonte declara valor 12.', 'titulo': 'Trecho do documento', 'anotacao': '', 'autor': 'Ana Lima',
            'tipo': 'trecho', 'transcricao_manual': False, 'requisicao_id': uuid.uuid4().hex})
        return {'tipo': 'humana', 'caso_id': 'alpha', 'registro_id': nota['registro']['id'], 'sha256': nota['sha256'], 'fonte': 0}

    def tres_tipos(self):
        """Primeira: evidência da IA igual ao que a IA disse (aceita). Segunda: da IA com a natureza e o suporte mudados por uma pessoa. Terceira: nota do caderno."""
        self.record = self.vincular(self.record, 0, [self.link(self.ia('E001'), natureza='alegacao_atribuida')])
        self.record = self.vincular(self.record, 2, [self.link(self.humana(), suporte='sustentado')])

    def evidencia(self, modelo, indice):
        return modelo['afirmacoes'][indice]['evidencias'][0]


class OrigemDoSuporteTest(Fixo):
    def test_cada_vinculo_diz_de_onde_vem_o_suporte_no_modelo(self):
        self.tres_tipos()
        m = self.modelo()
        aceita, alterada, pessoa = (self.evidencia(m, i) for i in range(3))
        self.assertEqual((aceita['de_onde_vem_o_suporte'], aceita['rotulo_da_origem_do_suporte'], aceita['alterado_por']), ('ia_aceita', 'Da IA, aceito por Repórter A', []))
        self.assertEqual(aceita['a_ia_disse'], {'suporte': 'sustentado', 'natureza': 'alegacao_atribuida', 'papel': 'suporte'})
        self.assertEqual(aceita['ligado_por']['por'], 'Repórter A')
        self.assertEqual((alterada['de_onde_vem_o_suporte'], alterada['rotulo_da_origem_do_suporte']), ('ia_alterada', 'Da IA, alterado por Repórter A'))
        campos = {a['campo']: (a['de'], a['para']) for a in alterada['alterado_por']}
        self.assertEqual(campos['natureza'], ('alegacao_atribuida', 'declaracao_documental'))
        self.assertEqual(campos['suporte'], ('sustentado', 'parcial'))
        self.assertTrue(all(a['por'] == 'Repórter A' and a['em_utc'] for a in alterada['alterado_por']))
        self.assertEqual((pessoa['de_onde_vem_o_suporte'], pessoa['rotulo_da_origem_do_suporte'], pessoa['a_ia_disse']),
                         ('pessoa', 'Escolhido por Repórter A', None))
        self.assertEqual([(x['campo'], x['de'], x['para'], x['por']) for x in pessoa['alterado_por']], [('suporte', 'nao_revisado', 'sustentado', 'Repórter A')],
                         'a nota do caderno começa "não revisada": o suporte foi escolha da pessoa')
        self.assertTrue(pessoa['ligado_por']['em_utc'])

    def test_o_vinculo_antigo_sem_registro_sai_como_nao_registrado_sem_inventar_ninguem(self):
        for vinculo, ligacao in (({'referencia': {'tipo': 'ia'}}, None), ({'referencia': {'tipo': 'ia'}}, {'por': 'X', 'em_utc': '2026-01-01T00:00:00+00:00'}),
                                 ({'referencia': {'tipo': 'humana'}}, None)):
            with self.subTest(vinculo=vinculo, ligacao=ligacao):
                o = dossie._origem_do_suporte(vinculo, ligacao)
                self.assertEqual((o['de_onde_vem_o_suporte'], o['a_ia_disse'], o['alterado_por']), ('nao_registrado', None, []))
                self.assertEqual(o['rotulo_da_origem_do_suporte'], 'Origem do vínculo não registrada (vínculo anterior ao registro)')

    def test_quem_ligou_vem_do_historico_e_a_frase_reescrita_herda_o_de_quem_a_antecedeu(self):
        self.tres_tipos()
        antes = self.evidencia(self.modelo(), 0)['ligado_por']
        outra = redacao.nova_versao(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                         texto='A fonte declara valor 12 milhões. O valor foi pago em 2021. A obra parou em março.'), CONTA)
        self.record = outra
        depois = self.evidencia(self.modelo(), 0)['ligado_por']
        self.assertEqual((depois['por'], depois['em_utc']), (antes['por'], antes['em_utc']))

    def test_o_json_e_o_pdf_trazem_os_tres_tipos_e_nao_dizem_mais_escolhido_por_pessoa_ou_pela_ia(self):
        self.tres_tipos()
        g = dossies.gerar_interno(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'texto_id': self.record['id']}, CONTA, AGORA,
                                  recortador=None)
        z = zipfile.ZipFile(io.BytesIO(dossies.arquivo(self.root, 'alpha', g['id'], 'pacote')[0]))
        j = json.loads(z.read('dossie.json'))
        texto = texto_do_pdf(z.read('dossie.pdf'))
        sem_espacos = limpo(texto)
        esperado = []
        for a in j['afirmacoes']:
            for e in a['evidencias']:
                esperado.append('De onde vem o suporte: ' + e['rotulo_da_origem_do_suporte'])
                if e['a_ia_disse']:
                    esperado.append(f'A IA disse: suporte «{e["a_ia_disse"]["suporte"]}», natureza «{e["a_ia_disse"]["natureza"]}»')
                esperado += [f'{x["campo"]} de «{x["de"]}» para «{x["para"]}»' for x in e['alterado_por']]
        for linha in esperado:
            self.assertIn(limpo(linha), sem_espacos, linha)
        self.assertEqual({e['de_onde_vem_o_suporte'] for a in j['afirmacoes'] for e in a['evidencias']}, {'ia_aceita', 'ia_alterada', 'pessoa'})
        self.assertNotIn('Escolhido por pessoa ou pela IA', texto)
        self.assertGreaterEqual(len(esperado), 6)


class PessoaPrevaleceTest(Fixo):
    def pedir_ajuste(self, indice):
        self.record = redacao.revisar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                           afirmacao_id=self.record['estado']['afirmacoes'][indice]['id'], decisao='precisa_de_ajuste',
                                                           observacao_revisao='Falta a fonte do pagamento.'), EDITORA)

    def test_com_pedido_de_ajuste_aberto_a_pessoa_prevalece_e_a_ia_aparece_como_a_ia_disse(self):
        self.tres_tipos()
        sem = self.modelo()['afirmacoes'][0]
        self.assertEqual((sem['estado_do_suporte'], sem['a_ia_disse']['prevalece_a_pessoa']), ('sustentada', False))
        self.pedir_ajuste(0)
        m = self.modelo()
        a = m['afirmacoes'][0]
        self.assertEqual((a['estado_do_suporte'], a['rotulo_do_estado']), ('ajuste_pedido', 'Ajuste pedido pelo editor'))
        self.assertEqual(a['a_ia_disse'], {'estado': 'sustentada', 'rotulo': 'Sustentada', 'prevalece_a_pessoa': True})
        self.assertEqual((a['quem_decidiu']['quem'], a['quem_decidiu']['por'], a['quem_decidiu']['decisao']), ('pessoa', 'Eda Editora', 'precisa_de_ajuste'))
        self.assertEqual(m['resumo']['por_estado']['ajuste_pedido'], 1)
        self.assertEqual(m['resumo']['por_estado']['sustentada'], 0)

    def test_o_pdf_mostra_a_decisao_da_pessoa_em_primeiro_e_a_ia_depois_sem_parecerem_do_mesmo_nivel(self):
        self.tres_tipos()
        self.pedir_ajuste(0)
        texto = texto_do_pdf(dossies_pdf(self))
        self.assertIn('[!] Ajuste pedido pelo editor', texto)
        self.assertIn(limpo('A IA disse: Sustentada (a decisão da pessoa prevalece)'), limpo(texto))
        self.assertLess(texto.index('[!] Ajuste pedido pelo editor'), texto.index('A IA disse: Sustentada'))
        self.assertNotIn('[+] Sustentada', texto.split('AF-alpha-02')[0])

    def test_o_pedido_de_ajuste_numa_afirmacao_sem_documento_e_sem_justificativa_continua_bloqueando_a_entrega(self):
        self.pedir_ajuste(2)
        m = self.modelo()
        a = m['afirmacoes'][2]
        self.assertEqual((a['estado_do_suporte'], a['a_ia_disse']['estado'], a['bloqueia_a_entrega']), ('ajuste_pedido', 'sem_suporte_documental', True))
        self.assertEqual(m['resumo']['bloqueiam_a_entrega'], 1)


class RespostaCorrigidaNoDossieTest(Fixo):
    def test_a_resposta_que_a_correcao_substituiu_continua_no_json_e_no_pdf_com_a_data(self):
        import outro_lado
        c = self.contato(afirmacoes=('AF-alpha-01',))
        negou = {'forma': 'literal', 'texto': 'Negamos qualquer irregularidade.', 'recebida_em': '2026-11-26'}
        c = outro_lado.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': c['id'], 'anterior_sha256': c['sha256'],
                                             'resposta': negou, 'sem_resposta_ate': None}, CONTA)
        corrigida = {'forma': 'resumo', 'texto': 'A secretaria reconhece o atraso no repasse.', 'recebida_em': '2026-11-28'}
        outro_lado.registrar(self.root, {'caso': 'alpha', 'requisicao_id': uuid.uuid4().hex, 'autor': 'x', 'id': c['id'], 'anterior_sha256': c['sha256'],
                                         'resposta': corrigida}, CONTA)
        m = self.modelo()
        contato = m['afirmacoes'][0]['outro_lado']['contatos'][0]
        self.assertEqual([r['texto'] for r in contato['respostas']], ['Negamos qualquer irregularidade.', 'A secretaria reconhece o atraso no repasse.'])
        texto = limpo(texto_do_pdf(dossies_pdf(self)))
        self.assertIn(limpo('Resposta anterior de'), texto)
        self.assertIn(limpo('“Negamos qualquer irregularidade.”'), texto)
        self.assertIn(limpo('A secretaria reconhece o atraso no repasse.'), texto)


class DossieDoExemploTest(Fixo):
    """CONTRATO_PRIMEIRO_USO, 5 (condição 3 do Maestro): o dossiê do exemplo diz que os documentos são fictícios e a conferência semeada aparece como fictícia."""
    MARCA = {'estado': 'conferida_no_original', 'por': 'Revisora fictícia do exemplo', 'em_utc': '2026-11-20T10:00:00+00:00', 'origem': 'pacote_de_exemplo'}

    def com_conferencia(self, marca):
        from unittest.mock import patch
        import vinculo_ia
        original = vinculo_ia.leitura
        return patch.object(vinculo_ia, 'leitura', side_effect=lambda *a, **k: {**original(*a, **k), 'conferencia_humana': marca})

    def test_caso_com_a_marca_do_exemplo_sai_com_o_aviso_na_primeira_pagina(self):
        self.assertEqual((self.modelo()['cabecalho']['exemplo'], self.modelo()['cabecalho']['aviso_do_exemplo']), (False, None))
        self.assertNotIn('documentos fictícios', texto_do_pdf(dossies_pdf(self)))
        (self.root / 'casos/alpha/exemplo.json').write_text(json.dumps({'marca': 'pacote_de_exemplo'}), encoding='utf-8')
        m = self.modelo()
        self.assertEqual((m['cabecalho']['exemplo'], m['cabecalho']['aviso_do_exemplo']), (True, 'Exemplo com documentos fictícios.'))
        primeira_pagina = PdfReader(io.BytesIO(dossies_pdf(self))).pages[0].extract_text()
        self.assertIn('Exemplo com documentos fictícios.', primeira_pagina)

    def test_a_conferencia_semeada_aparece_como_ficticia_nunca_como_pessoa_real(self):
        import dossie as modulo
        ficticia = modulo._conferencia_do_achado({'conferencia_humana': self.MARCA})
        self.assertEqual((ficticia['ficticia'], ficticia['rotulo']), (True, 'Revisora fictícia do exemplo (conferência fictícia)'))
        real = modulo._conferencia_do_achado({'conferencia_humana': {**self.MARCA, 'por': 'Ana Lima', 'origem': 'conta_autenticada_da_mesa'}})
        self.assertEqual((real['ficticia'], real['rotulo']), (False, 'Ana Lima'))
        self.assertIsNone(modulo._conferencia_do_achado({'conferencia_humana': None}))
        self.assertIsNone(modulo._conferencia_do_achado({}))

    def test_o_dossie_reconhece_o_exemplo_tambem_pela_origem_da_marca_e_o_pdf_traz_a_linha_da_conferencia(self):
        with self.com_conferencia(self.MARCA):
            m = self.modelo()
            self.assertTrue(m['cabecalho']['exemplo'], 'sem exemplo.json, só pela origem da marca')
            texto = limpo(texto_do_pdf(dossies_pdf(self)))
        self.assertIn(limpo('Exemplo com documentos fictícios.'), texto)
        self.assertIn(limpo('Achado conferido no original por Revisora fictícia do exemplo (conferência fictícia) em'), texto)
        with self.com_conferencia({**self.MARCA, 'por': 'Ana Lima', 'origem': 'conta_autenticada_da_mesa'}):
            m = self.modelo()
            self.assertFalse(m['cabecalho']['exemplo'])
            self.assertNotIn('fictícia', limpo(texto_do_pdf(dossies_pdf(self))))


def dossies_pdf(caso):
    import dossie_pdf
    modelo = caso.modelo()
    modelo['geracao'] = {'id': 'Z' + 'a' * 32, 'numero': 1, 'versao': 'interno', 'destinatario': None, 'gerado_por': 'Ana Lima', 'gerado_em_utc': AGORA.isoformat()}
    modelo['vlado'] = {'versao_dos_prompts': '1', 'commit': None}
    modelo['pacote'] = {'arquivos': [], 'nao_incluidos': []}
    return dossie_pdf.gerar_pdf(modelo)


if __name__ == '__main__':
    unittest.main()
