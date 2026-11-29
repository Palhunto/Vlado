"""LAI, entrega C: o texto do pedido e do recurso vindos do perfil, a resposta e a negativa como fonte do caderno, o pedido perdido
refeito e ligado ao antigo, e o ponto da LAI na retomada da apuração.

Sobre a apuração sintética de ``fixture_achados`` (a mesma de ``test_entrevistas``): as perguntas nascem das lacunas do quadro, cada
uma ligada a uma diligência de pedido via LAI. O "hoje" é fixo. Sem modelo e sem rede.
"""
from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_achados import Ambiente
from test_entrevistas import Base
import caderno
import continuidade
import diligencias
import entrevistas
import lai
import lai_registro as reg
import lai_texto
import rotas_lai

ANA = {'id': 'ana1', 'nome': 'Ana Lima'}
HOJE = date(2026, 12, 8)
FEDERAL = {'esfera': 'federal', 'poder': 'executivo'}
ORGAO = 'Secretaria Nacional de Transporte Escolar'


def rid():
    return uuid.uuid4().hex


class Entrega(Base, unittest.TestCase):
    def setUp(self):
        env, (_, _, _, second) = Ambiente.copia_completa()
        self.addCleanup(env.cleanup)
        self.preparar_caso(env, second)
        agora = patch.object(lai, 'hoje_no_sistema', return_value=HOJE)
        agora.start()
        self.addCleanup(agora.stop)
        self.hipotese(lacuna='Contrato do transporte escolar de 2025.')
        self.pergunta_lai = self.pergunta(self.lacuna(origem_lacuna='registrada'), tipo='pedido_lai', destinatario=ORGAO)
        self.diligencia = self.pergunta_lai['estado']['diligencia_id']

    def protocolo(self, diligencia=None, hoje=HOJE, **mudancas):
        corpo = {'caso': 'alpha', 'requisicao_id': rid(), 'autor': 'Ana Lima', 'diligencia_id': diligencia or self.diligencia, **FEDERAL,
                 'orgao': ORGAO, 'data': '2026-12-04', 'hora': '20:10', 'fuso': 'America/Sao_Paulo', 'canal': 'falabr',
                 'numero': '00000.000123/2026-01', 'identidade_preservada': False, **mudancas}
        return reg.criar(self.root, corpo, ANA, hoje)

    def evento(self, pedido, tipo, dados, hoje=HOJE, **extra):
        return reg.evento(self.root, {'caso': 'alpha', 'id': pedido['id'], 'requisicao_id': rid(), 'anterior_sha256': pedido['sha256'],
                                      'autor': 'Ana Lima', 'tipo': tipo, 'dados': dados, **extra}, ANA, hoje)

    def exportar(self, **extra):
        return entrevistas.exportar(self.root, 'alpha', [self.pergunta_lai['id']], 'pedido', **extra)['markdown']


class TextoDoPedidoTest(Entrega):
    def test_o_texto_do_pedido_diz_o_prazo_do_perfil_com_a_norma_de_cada_prazo(self):
        texto = self.exportar(ente=FEDERAL)
        self.assertIn('O prazo de resposta previsto é de 20 dias corridos (Lei 12.527/2011; Decreto 7.724/2012 (art. 11, § 1º; art. 15, § 1º)), '
                      'prorrogável por mais 10 dias corridos mediante justificativa expressa (Lei 12.527/2011 (art. 11, § 2º)).', texto)
        self.assertIn('Com fundamento na Lei nº 12.527/2011', texto)
        self.assertNotIn('prazo legal de resposta é de até 20 dias', texto, 'o texto fixo saiu')

    def test_sem_ente_nem_pedido_registrado_o_texto_nao_afirma_numero_de_dias(self):
        texto = self.exportar()
        self.assertIn('O prazo de resposta é o previsto na norma que regula o acesso à informação neste órgão.', texto)
        self.assertNotRegex(texto, r'\d+ dias')

    def test_ente_sem_perfil_conferido_nao_ganha_numero_de_dias(self):
        for ente in ({'esfera': 'municipal', 'poder': 'executivo', 'uf': 'SP', 'municipio': 'Marília'}, {'esfera': 'federal', 'poder': 'legislativo'}):
            with self.subTest(ente=ente):
                self.assertNotRegex(self.exportar(ente=ente), r'\d+ dias')

    def test_o_perfil_vem_do_pedido_ja_registrado_para_a_diligencia(self):
        self.protocolo()
        self.assertIn('prazo de resposta previsto é de 20 dias corridos', self.exportar())

    def test_prazos_informados_pela_pessoa_nao_entram_no_texto_como_se_fossem_conferidos(self):
        informados = {'norma': {'nome': 'Resolução 12/2020', 'artigo': 'arts. 5º a 9º', 'url': 'https://exemplo.leg.br/res12'},
                      'resposta_dias': 15, 'tipo_dia': 'uteis', 'inicio': 'dia_seguinte', 'instancias': [{'nome': 'Mesa', 'recorrer_dias': 10}]}
        self.protocolo(esfera='estadual', poder='legislativo', uf='SP', orgao='Assembleia', hora='10:00', prazos_informados=informados)
        self.assertNotRegex(self.exportar(), r'\d+ dias úteis')

    def test_ente_invalido_e_erro_de_formulario(self):
        with self.assertRaisesRegex(ValueError, 'esfera e o poder'):
            self.exportar(ente={'esfera': 'galactica', 'poder': 'executivo'})

    def test_a_rota_de_exportacao_aceita_o_ente_e_so_ele(self):
        import rotas_redacao
        corpo = {'caso': 'alpha', 'ids': [self.pergunta_lai['id']], 'formato': 'pedido', 'ente': FEDERAL}
        self.assertIn('20 dias corridos', rotas_redacao.executar(self.root, 'entrevistas-exportar', corpo)['markdown'])
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_redacao.executar(self.root, 'entrevistas-exportar', {**corpo, 'perfil': 'federal-executivo'})

    def test_os_fundamentos_do_recurso_tem_fonte_conferida_por_perfil(self):
        argumentos = lai_texto.carregar_argumentos()
        self.assertIn('federal-executivo', argumentos['perfis'])
        for motivo, item in argumentos['perfis']['federal-executivo']['motivos'].items():
            self.assertIn(motivo, reg.MOTIVOS)
            for fundamento in item['fundamentos']:
                self.assertTrue(fundamento['fonte']['url'].startswith('https://www.planalto.gov.br/'), motivo)
        self.assertEqual(set(argumentos['perfis']['federal-executivo']['motivos']), set(reg.MOTIVOS))


class TextoDoRecursoTest(Entrega):
    def negada(self, motivo='sigilo', hoje=HOJE):
        pedido = self.protocolo()
        return self.evento(pedido, 'resposta', {'resposta': 'negada', 'motivo': motivo, 'ciencia_em': '2026-12-07'}, hoje)

    def texto(self, pedido, **extra):
        return reg.texto_recurso(self.root, {'caso': 'alpha', 'id': pedido['id'], **extra}, HOJE)

    def test_o_rascunho_traz_o_pedido_original_a_resposta_o_que_falta_o_fundamento_e_a_norma(self):
        r = self.texto(self.negada())
        md = r['markdown']
        self.assertEqual(r['instancia']['id'], 'primeira')
        self.assertTrue(md.startswith('# Recurso: Superior hierárquico de quem decidiu'))
        for secao in ('## 1. O pedido original', '## 2. A resposta recebida', '## 3. O que falta', '## 4. Fundamentos do recurso', '## 5. Norma citada'):
            self.assertIn(secao, md)
        self.assertIn('Pedido nº 00000.000123/2026-01 registrado em 04/12/2026', md)
        self.assertIn(self.pergunta_lai['estado']['pergunta'].split('“')[0].strip()[:20], md.replace('\\', ''))
        self.assertIn('- **Resposta:** Negada.', md)
        self.assertIn('- **Ciência em:** 07/12/2026.', md)
        self.assertIn('- **Motivo alegado:** Sigilo.', md)
        self.assertIn('- [ ] ', md)
        self.assertIn('código de indexação', md)
        self.assertIn('Decreto 7.724/2012 (art. 19, § 1º)', md)
        self.assertIn('Lei 12.527/2011 (art. 7º, § 2º)', md)
        self.assertIn('(https://www.planalto.gov.br/', md)
        self.assertTrue(r['fundamentos_conferidos'])
        self.assertEqual(r['nome_arquivo'], 'recurso_alpha_2026-12-08.md')

    def test_a_nota_manda_conferir_no_modelo_e_o_alerta_do_assunto_novo_sempre_vem(self):
        r = self.texto(self.negada())
        self.assertIn('WikiLAI', r['nota'])
        self.assertIn('Transparência Brasil', r['nota'])
        self.assertIn('não protocola', r['nota'])
        self.assertIn('assunto_novo', [a['codigo'] for a in r['alertas']])
        self.assertIn('novo assunto', next(a for a in r['alertas'] if a['codigo'] == 'assunto_novo')['texto'])

    def test_o_motivo_sem_fundamento_conferido_pede_que_a_pessoa_escreva_o_dela(self):
        r = self.texto(self.negada(motivo='dado_pessoal'))
        self.assertFalse(r['fundamentos_conferidos'])
        self.assertIn('O Vlado não traz um fundamento conferido para este caso.', r['markdown'])

    def test_cada_motivo_conferido_cita_o_artigo_do_decreto(self):
        for motivo, artigo in (('pedido_generico', 'art. 13, I'), ('desproporcional', 'art. 13, II'),
                               ('trabalho_adicional', 'art. 13, III e parágrafo único')):
            with self.subTest(motivo=motivo):
                self.assertIn(f'Decreto 7.724/2012 ({artigo})', self.texto(self.negada_nova(motivo))['markdown'])

    def negada_nova(self, motivo):
        diligencia = self.pergunta(self.lacuna(origem_lacuna='registrada'), tipo='pedido_lai', destinatario=ORGAO + ' ' + motivo)['estado']['diligencia_id']
        pedido = self.protocolo(diligencia)
        return self.evento(pedido, 'resposta', {'resposta': 'negada', 'motivo': motivo, 'ciencia_em': '2026-12-07'})

    def test_sem_resposta_registrada_o_rascunho_descreve_o_silencio_e_avisa(self):
        r = self.texto(self.protocolo())
        self.assertIn('sem_resposta_registrada', [a['codigo'] for a in r['alertas']])
        self.assertIn('o órgão não respondeu', r['markdown'])
        self.assertIn('Pede-se a resposta ao pedido original.', r['markdown'])

    def test_o_prazo_perdido_do_recurso_oferece_duplicar(self):
        pedido = self.protocolo(data='2026-03-02', hora='10:00')
        pedido = self.evento(pedido, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-03-05'}, date(2026, 3, 6))
        r = reg.texto_recurso(self.root, {'caso': 'alpha', 'id': pedido['id']}, date(2026, 4, 10))
        perdido = next(a for a in r['alertas'] if a['codigo'] == 'prazo_de_recurso_perdido')
        self.assertTrue(perdido['pode_duplicar'])
        self.assertIn('refazer o pedido', perdido['texto'])

    def test_instancia_desconhecida_e_ente_sem_perfil_sao_recusados(self):
        pedido = self.negada()
        with self.assertRaisesRegex(ValueError, 'Escolha a instância'):
            self.texto(pedido, instancia='inventada')
        self.assertEqual(self.texto(pedido, instancia='cgu')['instancia']['id'], 'cgu')
        outra = self.pergunta(self.lacuna(origem_lacuna='registrada'), tipo='pedido_lai', destinatario='Assembleia')['estado']['diligencia_id']
        sem_perfil = self.protocolo(outra, esfera='estadual', poder='legislativo', uf='SP', orgao='Assembleia', hora='10:00')
        with self.assertRaisesRegex(ValueError, 'Sem perfil de prazos conferido'):
            self.texto(sem_perfil)

    def test_o_texto_da_pergunta_nao_vira_marcacao_no_rascunho(self):
        self.hipotese(lacuna='Valor *integral* em # parcela única.')
        diligencia = self.pergunta(self.lacuna(lacuna='Valor *integral* em # parcela única.'), tipo='pedido_lai', destinatario='Outro órgão')[
            'estado']['diligencia_id']
        pedido = self.protocolo(diligencia)
        md = self.texto(pedido)['markdown']
        self.assertNotIn('*integral*', md.replace('\\*', ''))
        self.assertIn('\\*integral\\*', md)

    def test_rascunho_so_le_e_nao_grava(self):
        pedido = self.negada()
        antes = sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file())
        self.texto(pedido)
        self.assertEqual(sorted(p.as_posix() for p in (self.root / 'casos').rglob('*') if p.is_file()), antes)

    def test_a_rota_aceita_so_caso_id_e_instancia(self):
        pedido = self.negada()
        r = rotas_lai.executar(self.root, 'lai-texto-recurso', {'caso': 'alpha', 'id': pedido['id']}, ANA, None)
        self.assertIn('markdown', r)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_lai.executar(self.root, 'lai-texto-recurso', {'caso': 'alpha', 'id': pedido['id'], 'perfil': 'x'}, ANA, None)


class RespostaComoFonteTest(Entrega):
    def resposta_com_fonte(self, resposta='negada', **mudancas):
        pedido = self.protocolo()
        dados = {'resposta': resposta, 'ciencia_em': '2026-12-07', 'fonte': {**self.resposta(trecho='O pedido foi negado por sigilo.'), 'transcricao_manual': True},  # o texto veio do e-mail do órgão,
                 **({'motivo': 'sigilo'} if resposta == 'negada' else {}), **mudancas}
        return pedido, self.evento(pedido, 'resposta', dados)

    def test_a_negativa_vira_registro_do_caderno_com_hash_e_data_de_recebimento(self):
        pedido, p = self.resposta_com_fonte()
        fonte = p['linha_do_tempo'][1]['dados']['fonte']
        self.assertEqual((fonte['tipo'], fonte['recebida_em']), ('humana', '2026-12-07'))
        self.assertRegex(fonte['sha256'], r'^[a-f0-9]{64}$')
        self.assertEqual(fonte['documento']['documento_id'], self.docs['documentos'][0]['documento_id'])
        nota = caderno.detalhe(self.root, 'alpha', fonte['registro_id'], fonte['sha256'])
        self.assertEqual(nota['registro']['titulo'], f'Negativa de {ORGAO}')
        self.assertIn('O pedido foi negado por sigilo.', str(nota['registro']))
        self.assertNotIn('payload', p['linha_do_tempo'][1]['dados']['fonte'])

    def test_a_resposta_concedida_tambem_entra_e_o_titulo_diz_resposta(self):
        _, p = self.resposta_com_fonte('concedida')
        fonte = p['linha_do_tempo'][1]['dados']['fonte']
        self.assertEqual(caderno.detalhe(self.root, 'alpha', fonte['registro_id'], fonte['sha256'])['registro']['titulo'], f'Resposta de {ORGAO}')

    def test_o_documento_entra_como_resposta_da_diligencia_do_pedido(self):
        _, p = self.resposta_com_fonte()
        estado = diligencias.detalhe(self.root, 'alpha', self.diligencia)['diligencia']
        self.assertEqual(estado['estado'], 'resposta_recebida')
        self.assertEqual([d['documento_id'] for d in estado['respostas'][0]['documentos']], [self.docs['documentos'][0]['documento_id']])

    def test_sem_a_data_de_ciencia_a_data_de_recebimento_e_a_do_registro(self):
        pedido = self.protocolo()
        dados = {'resposta': 'concedida', 'fonte': self.resposta()}
        p = self.evento(pedido, 'resposta', dados)
        self.assertRegex(p['linha_do_tempo'][1]['dados']['fonte']['recebida_em'], r'^\d{4}-\d{2}-\d{2}$')

    def test_repetir_o_registro_nao_duplica_o_caderno_nem_a_resposta_da_diligencia(self):
        pedido = self.protocolo()
        requisicao = rid()
        corpo = {'caso': 'alpha', 'id': pedido['id'], 'requisicao_id': requisicao, 'anterior_sha256': pedido['sha256'], 'autor': 'Ana Lima',
                 'tipo': 'resposta', 'dados': {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-12-07', 'fonte': self.resposta()}}
        primeira = reg.evento(self.root, corpo, ANA, HOJE)
        antes = len(caderno.listar(self.root, 'alpha')['resultados']) if 'resultados' in caderno.listar(self.root, 'alpha') else None
        segunda = reg.evento(self.root, corpo, ANA, HOJE)
        self.assertEqual(segunda['linha_do_tempo'][1]['dados']['fonte'], primeira['linha_do_tempo'][1]['dados']['fonte'])
        self.assertEqual(len(segunda['linha_do_tempo']), 2)
        self.assertEqual(len(diligencias.detalhe(self.root, 'alpha', self.diligencia)['diligencia']['respostas']), 1)
        if antes is not None:
            self.assertEqual(len(caderno.listar(self.root, 'alpha')['resultados']), antes)

    def test_a_fonte_e_opcional_e_o_resto_do_evento_nao_muda(self):
        pedido = self.protocolo()
        p = self.evento(pedido, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-12-07'})
        self.assertNotIn('fonte', p['linha_do_tempo'][1]['dados'])
        self.assertEqual(diligencias.detalhe(self.root, 'alpha', self.diligencia)['diligencia']['estado'], 'a_solicitar')

    def test_fonte_mal_formada_ou_em_outro_tipo_de_evento_e_recusada(self):
        pedido = self.protocolo()
        base = {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-12-07'}
        for fonte in ('texto', {**self.resposta(), 'extra': 1}, {'documento_id': 'X'}):
            with self.subTest(fonte=fonte), self.assertRaises(ValueError):
                self.evento(pedido, 'resposta', {**base, 'fonte': fonte})
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            self.evento(pedido, 'cumprimento', {'em': '2026-12-10', 'entregue': 'x', 'fonte': self.resposta()})
        self.assertEqual(len(reg.detalhe(self.root, 'alpha', pedido['id'], HOJE)['linha_do_tempo']), 1, 'nada foi gravado')

    def test_a_correcao_da_resposta_nao_perde_a_fonte_e_nao_aceita_outra(self):
        pedido, p = self.resposta_com_fonte()
        corrigido = self.evento(p, 'correcao', {'corrige': 2, 'motivo': 'A ciência foi em 08/12.',
                                                 'dados': {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-12-08'}})
        resposta = corrigido['linha_do_tempo'][1]
        self.assertEqual(resposta['dados_efetivos']['ciencia_em'], '2026-12-08')
        self.assertEqual(resposta['dados_efetivos']['fonte'], resposta['dados']['fonte'], 'o registro no caderno continua valendo')
        with self.assertRaisesRegex(ValueError, 'entra com o registro da resposta'):
            self.evento(corrigido, 'correcao', {'corrige': 2, 'motivo': 'x', 'dados': {'resposta': 'negada', 'motivo': 'sigilo', 'fonte': self.resposta()}})

    def test_o_texto_do_recurso_cita_o_registro_do_caderno(self):
        pedido, p = self.resposta_com_fonte()
        fonte = p['linha_do_tempo'][1]['dados']['fonte']
        r = reg.texto_recurso(self.root, {'caso': 'alpha', 'id': pedido['id']}, HOJE)
        self.assertIn(f'**Registro no caderno:** {fonte["registro_id"]} (recebida em 07/12/2026)', r['markdown'])

    def test_o_motor_nao_le_a_fonte_e_o_calculo_segue_igual(self):
        pedido = self.protocolo()
        sem = self.evento(pedido, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-12-07'})
        _, com = self.resposta_com_fonte()
        self.assertEqual([i.get('data') for i in sem['prazos_calculados']], [i.get('data') for i in com['prazos_calculados']])


class PedidoPerdidoTest(Entrega):
    def perdido(self, hoje=date(2026, 4, 10)):
        pedido = self.protocolo(data='2026-03-02', hora='10:00')
        return self.evento(pedido, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-03-05'}, date(2026, 3, 6)), hoje

    def duplicar(self, pedido, hoje, **extra):
        return reg.duplicar(self.root, {'caso': 'alpha', 'id': pedido['id'], 'requisicao_id': rid(), 'autor': 'Ana Lima', **extra}, ANA, hoje)

    def test_so_o_pedido_que_perdeu_o_prazo_pode_ser_duplicado(self):
        pedido, hoje = self.perdido()
        self.assertFalse(reg.detalhe(self.root, 'alpha', pedido['id'], date(2026, 3, 8))['pode_duplicar'], 'a janela de recurso ainda está aberta')
        self.assertTrue(reg.detalhe(self.root, 'alpha', pedido['id'], hoje)['pode_duplicar'])
        with self.assertRaisesRegex(ValueError, 'Só se refaz um pedido que perdeu o prazo'):
            self.duplicar(pedido, date(2026, 3, 8))
        self.assertTrue(next(c for c in reg.listar(self.root, 'alpha', hoje)['pedidos'] if c['id'] == pedido['id'])['pode_duplicar'])

    def test_duplicar_cria_a_diligencia_nova_ligada_ao_antigo_e_devolve_o_rascunho_do_protocolo(self):
        pedido, hoje = self.perdido()
        nova = self.duplicar(pedido, hoje)
        self.assertFalse(nova['existente'])
        self.assertNotEqual(nova['diligencia_id'], self.diligencia)
        diligencia = diligencias.detalhe(self.root, 'alpha', nova['diligencia_id'])['diligencia']
        self.assertEqual((diligencia['tipo'], diligencia['destinatario'], diligencia['vem_de']),
                         ('pedido_lai', ORGAO, {'tipo': 'pedido_lai', 'pedido': pedido['id']}))
        self.assertIn('Refaz o pedido 00000.000123/2026-01', diligencia['observacao'] if 'observacao' in diligencia else
                      diligencias.detalhe(self.root, 'alpha', nova['diligencia_id'])['historico'][0]['observacao'])
        self.assertEqual(nova['rascunho_do_protocolo'], {**FEDERAL, 'orgao': ORGAO, 'canal': 'falabr', 'identidade_preservada': False})
        self.assertIn('lai-criar', nova['proximo_passo'])

    def test_o_mesmo_pedido_perdido_da_um_so_pedido_novo(self):
        pedido, hoje = self.perdido()
        primeira, segunda = self.duplicar(pedido, hoje), self.duplicar(pedido, hoje)
        self.assertEqual((segunda['existente'], segunda['diligencia_id']), (True, primeira['diligencia_id']))
        vivas = [d for d in diligencias.listar(self.root, 'alpha')['resultados'] if d['diligencia'].get('vem_de')]
        self.assertEqual(len(vivas), 1)

    def test_o_protocolo_do_pedido_novo_fica_ligado_ao_antigo_nos_dois_sentidos(self):
        pedido, hoje = self.perdido()
        nova = self.duplicar(pedido, hoje)
        novo = self.protocolo(nova['diligencia_id'], hoje, data='2026-04-10', hora='10:00', numero='00000.000999/2026-02')
        self.assertEqual(novo['refaz'], {'pedido': pedido['id'], 'orgao': ORGAO, 'numero': '00000.000123/2026-01'})
        self.assertIsNone(pedido.get('refaz'))
        antigo = reg.detalhe(self.root, 'alpha', pedido['id'], hoje)
        self.assertEqual(antigo['refeito_por'], [novo['id']])
        self.assertEqual(reg.detalhe(self.root, 'alpha', novo['id'], hoje)['refeito_por'], [])
        self.assertTrue(next(c for c in reg.listar(self.root, 'alpha', hoje)['pedidos'] if c['id'] == novo['id'])['refaz'])

    def test_pedido_inexistente_ou_de_outra_apuracao_e_recusado(self):
        with self.assertRaisesRegex(ValueError, 'não encontrado'):
            reg.duplicar(self.root, {'caso': 'alpha', 'id': 'L' + 'a' * 32, 'requisicao_id': rid()}, ANA, HOJE)
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            reg.duplicar(self.root, {'caso': 'alpha', 'id': 'L' + 'a' * 32, 'requisicao_id': rid(), 'vem_de': {}}, ANA, HOJE)

    def test_pela_rota_e_so_com_os_campos_da_lista_branca(self):
        pedido, _ = self.perdido()
        with patch.object(lai, 'hoje_no_sistema', return_value=date(2026, 4, 10)):
            r = rotas_lai.executar(self.root, 'lai-duplicar', {'caso': 'alpha', 'id': pedido['id'], 'requisicao_id': rid()}, ANA, None)
            self.assertTrue(r['diligencia_id'].startswith('G'))
            with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
                rotas_lai.executar(self.root, 'lai-duplicar', {'caso': 'alpha', 'id': pedido['id'], 'requisicao_id': rid(), 'tipo': 'x'}, ANA, None)


class BarraDaCTest(Entrega):
    """B1, R1, R2 e N1 da Coruja sobre a entrega C."""

    def perdido(self):
        pedido = self.protocolo(data='2026-03-02', hora='10:00')
        return self.evento(pedido, 'resposta', {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-03-05'}, date(2026, 3, 6))

    def duplicar(self, pedido, **extra):
        return reg.duplicar(self.root, {'caso': 'alpha', 'id': pedido['id'], 'requisicao_id': rid(), 'autor': 'Ana Lima', **extra}, ANA, date(2026, 4, 10))

    def cancelar(self, diligencia_id):
        atual = diligencias.detalhe(self.root, 'alpha', diligencia_id)
        estado = atual['diligencia']
        diligencias.salvar(self.root, {'caso': 'alpha', 'requisicao_id': rid(), 'autor': 'Ana Lima', 'diligencia_id': diligencia_id,
                                       'anterior_sha256': atual['sha256'], 'acao': estado['acao'], 'responsavel': estado['responsavel'],
                                       'prazo': None, 'estado': 'cancelada', 'observacao': 'Cancelada.'}, 'atualizar', ANA)

    def test_cancelar_a_diligencia_do_pedido_novo_nao_libera_um_segundo_pedido_novo(self):
        """A cena da Coruja: duplicar, registrar o protocolo do novo 1, cancelar a diligência dele, duplicar de novo. O pedido perdido
        continua com um só pedido novo: o segundo duplicar devolve o que já refaz."""
        antigo = self.perdido()
        primeira = self.duplicar(antigo)
        novo1 = self.protocolo(primeira['diligencia_id'], date(2026, 4, 10), data='2026-04-10', hora='10:00', numero='00000.000999/2026-02')
        self.cancelar(primeira['diligencia_id'])
        segunda = self.duplicar(antigo)
        self.assertEqual((segunda['existente'], segunda['pedido_novo'], segunda['diligencia_id'], segunda['diligencia_cancelada']),
                         (True, novo1['id'], primeira['diligencia_id'], True))
        self.assertEqual(reg.detalhe(self.root, 'alpha', antigo['id'], date(2026, 4, 10))['refeito_por'], [novo1['id']])
        self.assertEqual(len([d for d in diligencias.listar(self.root, 'alpha')['resultados'] if d['diligencia'].get('vem_de')]), 1,
                         'nenhuma diligência de origem nova nasceu')

    def test_o_primeiro_duplicar_sem_protocolo_ainda_devolve_a_mesma_diligencia(self):
        antigo = self.perdido()
        primeira, segunda = self.duplicar(antigo), self.duplicar(antigo)
        self.assertEqual((segunda['existente'], segunda['diligencia_id'], segunda['pedido_novo']), (True, primeira['diligencia_id'], None))

    def test_o_protocolo_recusa_um_segundo_refaz_do_mesmo_pedido(self):
        """Mesmo que uma diligência de origem apareça por outro caminho (aqui, criada à mão pelo código confiável), o protocolo não
        nasce com um segundo ``refaz`` para o mesmo pedido."""
        antigo = self.perdido()
        primeira = self.duplicar(antigo)
        self.protocolo(primeira['diligencia_id'], date(2026, 4, 10), data='2026-04-10', hora='10:00')
        self.cancelar(primeira['diligencia_id'])
        outra = diligencias.salvar(self.root, {
            'caso': 'alpha', 'requisicao_id': rid(), 'autor': 'Ana Lima', 'origem': None, 'acao': 'Refaz de novo', 'responsavel': 'Ana Lima',
            'prazo': None, 'tipo': 'pedido_lai', 'destinatario': ORGAO, 'vem_de': {'tipo': 'pedido_lai', 'pedido': antigo['id']}}, 'criar', ANA,
            confiavel=True)
        with self.assertRaisesRegex(ValueError, 'já foi refeito pelo pedido L'):
            self.protocolo(outra['id'], date(2026, 4, 10), data='2026-04-11', hora='10:00')
        self.assertEqual(len(reg.detalhe(self.root, 'alpha', antigo['id'], date(2026, 4, 10))['refeito_por']), 1)

    def test_a_rota_das_diligencias_nao_cria_origem_de_pedido_de_lai(self):
        """R1: ``diligencias-criar`` com ``vem_de`` de pedido de LAI vivo contornava o "só se perdeu o prazo"."""
        vivo = self.protocolo()
        corpo = {'caso': 'alpha', 'requisicao_id': rid(), 'autor': 'Ana Lima', 'origem': None, 'acao': 'Refazer', 'responsavel': 'Ana Lima',
                 'prazo': None, 'tipo': 'pedido_lai', 'destinatario': ORGAO, 'vem_de': {'tipo': 'pedido_lai', 'pedido': vivo['id']}}
        with self.assertRaisesRegex(ValueError, 'só se refaz pela duplicação'):
            diligencias.salvar(self.root, corpo, 'criar', ANA)
        import rotas_caderno
        with self.assertRaisesRegex(ValueError, 'só se refaz pela duplicação'):
            rotas_caderno.executar(self.root, 'diligencias-criar', corpo, ANA)
        self.assertEqual([d for d in diligencias.listar(self.root, 'alpha')['resultados'] if d['diligencia'].get('vem_de')], [])

    def test_a_diligencia_de_origem_gravada_continua_legivel(self):
        antigo = self.perdido()
        nova = self.duplicar(antigo)
        lida = diligencias.detalhe(self.root, 'alpha', nova['diligencia_id'])['diligencia']
        self.assertEqual(lida['vem_de'], {'tipo': 'pedido_lai', 'pedido': antigo['id']})
        self.assertTrue(diligencias.listar(self.root, 'alpha')['resultados'])

    def test_a_fonte_da_resposta_nao_cria_o_registro_do_caderno_se_o_pedido_mudou(self):
        """R2: o registro do caderno e a resposta da diligência só nascem depois de a conferência de conflito passar, sob a trava."""
        pedido = self.protocolo()
        corpo = {'caso': 'alpha', 'id': pedido['id'], 'requisicao_id': rid(), 'anterior_sha256': pedido['sha256'], 'autor': 'Ana Lima',
                 'tipo': 'resposta', 'dados': {'resposta': 'negada', 'motivo': 'sigilo', 'ciencia_em': '2026-12-07', 'fonte': self.resposta()}}
        notas_antes = sorted(p.name for p in (self.root / 'casos/alpha/caderno').rglob('*.json')) if (self.root / 'casos/alpha/caderno').exists() else []
        original = reg._ler_cadeia

        def cadeia_que_mudou_na_trava(root, case, identificador):
            eventos, ultimo = original(root, case, identificador)
            return (eventos, 'f' * 64) if (self.root / 'casos/alpha/lai/.trava').exists() else (eventos, ultimo)

        with patch.object(reg, '_ler_cadeia', cadeia_que_mudou_na_trava):
            with self.assertRaisesRegex(ValueError, 'O pedido mudou'):
                reg.evento(self.root, corpo, ANA, HOJE)
        notas_depois = sorted(p.name for p in (self.root / 'casos/alpha/caderno').rglob('*.json')) if (self.root / 'casos/alpha/caderno').exists() else []
        self.assertEqual(notas_depois, notas_antes, 'nada foi criado no caderno')
        self.assertEqual(diligencias.detalhe(self.root, 'alpha', self.diligencia)['diligencia']['estado'], 'a_solicitar')

    def test_o_fundamento_do_generico_e_do_desproporcional_nao_atribui_a_norma_o_que_ela_nao_diz(self):
        """N1: o art. 13, I e II, é a regra que a negativa invoca; o texto é o argumento da pessoa, não algo que a norma garanta."""
        for motivo, artigo in (('pedido_generico', 'art. 13, I'), ('desproporcional', 'art. 13, II')):
            with self.subTest(motivo=motivo):
                md = reg.texto_recurso(self.root, {'caso': 'alpha', 'id': self.negada_nova(motivo)['id']}, HOJE)['markdown']
                self.assertIn(f'regra citada pela negativa: Decreto 7.724/2012 ({artigo})', md)
                self.assertIn('motivo de recusa que o decreto prevê', md)
                self.assertNotIn('em vez de negar', md)
                self.assertNotIn('Pede-se que o órgão', md)
        sigilo = reg.texto_recurso(self.root, {'caso': 'alpha', 'id': self.negada_nova('sigilo')['id']}, HOJE)['markdown']
        self.assertIn('Pede-se que o órgão informe o fundamento legal', sigilo)
        self.assertNotIn('regra citada pela negativa', sigilo, 'onde a norma sustenta o pedido, o texto segue como estava')

    def negada_nova(self, motivo):
        diligencia = self.pergunta(self.lacuna(origem_lacuna='registrada'), tipo='pedido_lai', destinatario=ORGAO + ' ' + motivo)['estado']['diligencia_id']
        pedido = self.protocolo(diligencia)
        return self.evento(pedido, 'resposta', {'resposta': 'negada', 'motivo': motivo, 'ciencia_em': '2026-12-07'})

    def test_o_papel_da_norma_e_conferido_no_carregamento(self):
        import json
        import tempfile
        argumentos = lai_texto.carregar_argumentos()
        for motivo in ('pedido_generico', 'desproporcional'):
            self.assertEqual(argumentos['perfis']['federal-executivo']['motivos'][motivo]['fundamentos'][0]['papel_da_norma'], 'regra_citada_pela_negativa')
        ruim = json.loads(json.dumps(argumentos))
        ruim['perfis']['federal-executivo']['motivos']['sigilo']['fundamentos'][0]['papel_da_norma'] = 'garante_tudo'
        with tempfile.TemporaryDirectory() as pasta:
            (Path(pasta) / 'argumentos.json').write_text(json.dumps(ruim), encoding='utf-8')
            with self.assertRaisesRegex(lai.ErroLai, 'papel da norma'):
                lai_texto.carregar_argumentos(pasta)


class PontoNaRetomadaTest(Entrega):
    def resumo(self, hoje):
        with patch.object(lai, 'hoje_no_sistema', return_value=hoje):
            return continuidade.resumo_caso(self.root, 'alpha')

    def test_sem_pedido_de_lai_o_ponto_existe_e_nao_pende(self):
        r = self.resumo(HOJE)
        self.assertEqual({k: r['lai'][k] for k in ('quadro', 'pendentes', 'vencem', 'vencidos', 'total', 'area', 'erro')},
                         {'quadro': 'lai', 'pendentes': 0, 'vencem': 0, 'vencidos': 0, 'total': 0, 'area': 'diligencias', 'erro': None})
        self.assertNotIn('lai', [p['tipo'] for p in r['pendencias']])
        self.assertEqual([q['quadro'] for q in r['quadros']], ['hipoteses', 'diligencias', 'tabelas'], 'os quadros que a tela conhece não mudam')

    def test_o_pedido_que_vence_em_ate_cinco_dias_pende_na_area_das_diligencias(self):
        self.protocolo()  # 04/12 20h10: vence em 28/12
        r = self.resumo(date(2026, 12, 24))
        self.assertEqual((r['lai']['total'], r['lai']['vencem'], r['lai']['vencidos'], r['lai']['pendentes']), (1, 1, 0, 1))
        self.assertIn(('lai', 'pedidos', 'vencem', 'diligencias'), [(p['tipo'], p['id'], p['motivo'], p['area']) for p in r['pendencias']])

    def test_o_pedido_vencido_pende_como_vencido(self):
        self.protocolo()
        r = self.resumo(date(2027, 1, 20))
        self.assertEqual((r['lai']['vencidos'], r['lai']['pendentes']), (1, r['lai']['vencem'] + 1))
        self.assertIn(('lai', 'pedidos', 'vencidos'), [(p['tipo'], p['id'], p['motivo']) for p in r['pendencias']])

    def test_o_pedido_em_dia_conta_no_total_e_nao_pende(self):
        self.protocolo()
        r = self.resumo(date(2026, 12, 8))
        self.assertEqual((r['lai']['total'], r['lai']['pendentes']), (1, 0))

    def test_registro_ilegivel_vira_codigo_fixo_sem_o_texto_da_excecao(self):
        pedido = self.protocolo()
        arquivo = sorted((self.root / 'casos/alpha/lai' / pedido['id']).glob('*.json'))[0]
        arquivo.write_text('{"quebrado": ', encoding='utf-8')
        r = self.resumo(HOJE)
        # A lista isola o pedido ilegível (não derruba): a retomada o conta à parte e o põe como pendência de erro.
        self.assertEqual((r['lai']['erro'], r['lai']['pendentes'], r['lai']['ilegiveis'], r['lai']['total']), (None, 0, 1, 1))
        self.assertIn(('lai', 'pedidos', 'erro'), [(p['tipo'], p['id'], p['motivo']) for p in r['pendencias']])
        self.assertNotIn(str(self.root), str(r['lai']))


if __name__ == '__main__':
    unittest.main()
