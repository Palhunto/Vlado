"""LAI na Mesa, entrega A: o motor de prazos (scripts/lai.py), o perfil federal e o calendário. Sem rota, sem apuração, sem modelo.

Cobre a seção 5 dos requisitos da Lupa (06-lai-prazos.md): os dois exemplos de calendário da tabela 4.3 com o corte das 19h e o
ajuste de fim de semana; prorrogação comunicada no 21º dia; abertura e fechamento da reclamação; a cadeia federal completa
(1ª e 2ª instâncias, CGU e CMRI sem data); o perfil de MT sem instância hierárquica e com 20 dias para a comissão; o do município
de São Paulo com início no primeiro dia útil subsequente; ente sem perfil; ciência ausente; mudança de versão do perfil; e os dados
(feriados e pontos facultativos de 2026 conferidos na Portaria MGI 11.460/2025). Os perfis de MT e do município de SP existem só
aqui, como fixture do formato: nenhum deles entra em modelos/ antes de a consolidação ser conferida.
"""
from copy import deepcopy
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import lai

FEDERAL = lai.carregar_perfil('federal-executivo')
VERSAO = FEDERAL['versao']
FERIADOS = lai.carregar_feriados()


def fonte(norma='Norma de teste', artigo='art. 1º'):
    return {'norma': norma, 'artigo': artigo, 'url': 'https://exemplo.gov.br/norma', 'conferida_em': '2026-11-27'}


def prazo(dias, **extra):
    return {'dias': dias, 'fonte': fonte(), **extra}


def perfil_de_mato_grosso():
    """Fixture do formato: sem instância hierárquica; direto ao Secretário-Controlador e, depois, à comissão, com 20 dias."""
    perfil = deepcopy(FEDERAL)
    perfil.update(id='mato-grosso-teste', ente={'esfera': 'estadual', 'poder': 'executivo', 'nome': 'Executivo de Mato Grosso (fixture)'},
                  omissao=None)
    perfil['contagem']['data_base']['corte'] = None
    perfil['contagem']['calendario'] = {'feriados_nacionais': True, 'pontos_facultativos': None}
    perfil['instancias'] = [
        {'id': 'controladoria', 'nome': 'Secretário-Controlador Geral do Estado', 'recorrer': prazo(10), 'decidir': prazo(5),
         'decisao_conta_de': 'apresentacao'},
        {'id': 'comissao', 'nome': 'Comissão Mista de Reavaliação de Informações', 'recorrer': prazo(20), 'decidir': prazo(5),
         'decisao_conta_de': 'apresentacao'}]
    return lai.validar_perfil(perfil)


def perfil_do_municipio_de_sao_paulo():
    """Fixture do formato: a contagem começa no primeiro dia útil subsequente à ciência."""
    perfil = deepcopy(FEDERAL)
    perfil.update(id='municipio-sao-paulo-teste', ente={'esfera': 'municipal', 'poder': 'executivo', 'nome': 'Município de São Paulo (fixture)'},
                  omissao=None)
    perfil['contagem']['inicio'] = 'primeiro_dia_util_subsequente'
    perfil['contagem']['data_base']['corte'] = None
    perfil['contagem']['calendario'] = {'feriados_nacionais': True, 'pontos_facultativos': None}
    perfil['instancias'] = [
        {'id': 'revisao', 'nome': 'Autoridade máxima (pedido de revisão)', 'recorrer': prazo(10), 'decidir': prazo(5), 'decisao_conta_de': 'apresentacao'},
        {'id': 'controladoria', 'nome': 'Controladoria Geral do Município', 'recorrer': prazo(10), 'decidir': prazo(5), 'decisao_conta_de': 'apresentacao'}]
    return lai.validar_perfil(perfil)


def calendario(perfil=FEDERAL, **opcoes):
    return lai.montar_calendario(perfil, FERIADOS, **opcoes)


def protocolo(dia='2026-03-02', hora='10:00', fuso=None):
    return {'tipo': 'protocolo', 'data': dia, 'hora': hora, **({'fuso': fuso} if fuso else {})}


def codigos(avisos):
    return [a['codigo'] for a in avisos]


class DatasDeReferenciaTest(unittest.TestCase):
    """Os dois exemplos da tabela 4.3, com o corte das 19h e o ajuste de fim de semana."""

    def calcular(self, dia, hora, **opcoes):
        return lai.calcular(FEDERAL, calendario(**opcoes), {'data': dia, 'hora': hora})

    def test_pedido_de_sexta_as_20h_conta_como_de_segunda_e_vence_na_segunda(self):
        r = self.calcular('2026-12-04', '20:00')  # sexta-feira
        self.assertEqual((r['d0'], r['movido'], r['motivo']), ('2026-12-07', True, 'depois_do_corte'))
        self.assertEqual(r['resposta']['inicial']['bruta'], '2026-12-27')  # domingo
        self.assertEqual((r['resposta']['inicial']['data'], r['resposta']['inicial']['ajustado'], r['resposta']['inicial']['motivo_do_ajuste']),
                         ('2026-12-28', True, 'fim_de_semana'))
        self.assertEqual((r['resposta']['prorrogado']['data'], r['resposta']['prorrogado']['ajustado']), ('2027-01-06', False))  # quarta
        self.assertIn('07/12/2026', r['texto_da_data_base'])

    def test_feriados_no_meio_do_prazo_contam_e_a_prorrogacao_que_cai_no_sabado_passa_para_a_segunda(self):
        r = self.calcular('2026-12-10', '10:00')  # quinta-feira, antes do corte
        self.assertEqual((r['d0'], r['movido']), ('2026-12-10', False))
        self.assertEqual((r['resposta']['inicial']['data'], r['resposta']['inicial']['ajustado']), ('2026-12-30', False))  # quarta, com 25/12 contado
        self.assertEqual((r['resposta']['prorrogado']['bruta'], r['resposta']['prorrogado']['data']), ('2027-01-09', '2027-01-11'))  # sábado -> segunda
        self.assertEqual(r['resposta']['prorrogado']['motivo_do_ajuste'], 'fim_de_semana')

    def test_as_duas_datas_e_a_norma_de_cada_uma_sempre_aparecem(self):
        r = self.calcular('2026-12-10', '10:00')
        self.assertIn('art. 11, § 1º', r['resposta']['inicial']['norma'])
        self.assertIn('art. 11, § 2º', r['resposta']['prorrogado']['norma'])
        self.assertEqual(r['perfil']['id'], 'federal-executivo')
        self.assertEqual(len(r['perfil']['sha256']), 64)

    def test_o_corte_e_as_19h_em_ponto(self):
        self.assertEqual(self.calcular('2026-03-02', '18:59')['d0'], '2026-03-02')  # segunda, antes do corte
        self.assertEqual(self.calcular('2026-03-02', '19:00')['d0'], '2026-03-03')  # no corte, já conta como do dia seguinte
        self.assertEqual(self.calcular('2026-03-02', '23:59')['d0'], '2026-03-03')

    def test_pedido_em_dia_sem_expediente_passa_para_o_proximo_dia_util(self):
        sabado = self.calcular('2026-03-07', '10:00')
        self.assertEqual((sabado['d0'], sabado['motivo']), ('2026-03-09', 'dia_sem_expediente'))
        feriado = self.calcular('2026-04-21', '09:00')  # Tiradentes, terça-feira
        self.assertEqual((feriado['d0'], feriado['motivo']), ('2026-04-22', 'dia_sem_expediente'))
        facultativo = self.calcular('2026-04-20', '09:00')  # ponto facultativo federal: dia sem expediente no órgão federal
        self.assertEqual(facultativo['d0'], '2026-04-22')  # 20 (facultativo) e 21 (feriado) pulados
        quinta_depois_do_corte = self.calcular('2026-04-30', '20:00')  # quinta, depois do corte; sexta 1º/5 é feriado
        self.assertEqual(quinta_depois_do_corte['d0'], '2026-05-04')

    def test_sem_a_hora_o_prazo_fica_pendente_e_nao_e_estimado(self):
        r = lai.calcular(FEDERAL, calendario(), {'data': '2026-03-02'})
        self.assertEqual((r['estado'], r['falta']), ('pendente', ['hora_do_protocolo']))
        self.assertNotIn('d0', r)

    def test_fuso_diferente_do_sistema_avisa_e_o_corte_vale_no_horario_do_sistema(self):
        # Mato Grosso está uma hora atrás de Brasília: 18:30 em Cuiabá são 19:30 no sistema, depois do corte.
        r = lai.calcular(FEDERAL, calendario(), {'data': '2026-03-02', 'hora': '18:30', 'fuso': 'America/Cuiaba'})
        self.assertEqual((r['d0'], r['motivo']), ('2026-03-03', 'depois_do_corte'))
        self.assertIn('fuso_diferente', codigos(r['avisos']))
        mesmo = lai.calcular(FEDERAL, calendario(), {'data': '2026-03-02', 'hora': '18:30', 'fuso': 'America/Sao_Paulo'})
        self.assertEqual((mesmo['d0'], 'fuso_diferente' in codigos(mesmo['avisos'])), ('2026-03-02', False))
        deslocamento = lai.calcular(FEDERAL, calendario(), {'data': '2026-03-02', 'hora': '18:30', 'fuso': '-04:00'})
        self.assertEqual(deslocamento['d0'], '2026-03-03')

    def test_fuso_invalido_e_data_invalida_sao_recusados(self):
        for ruim in ({'data': '2026-03-02', 'hora': '10:00', 'fuso': 'Marte/Olimpo'}, {'data': '2026-02-30', 'hora': '10:00'},
                     {'data': '02/03/2026', 'hora': '10:00'}, {'data': '2026-03-02', 'hora': '25:00'}, {'data': '2026-03-02', 'hora': '10h'}):
            with self.subTest(ruim=ruim), self.assertRaises(lai.ErroLai):
                lai.calcular(FEDERAL, calendario(), ruim)

    def test_antes_de_2019_o_fuso_pode_ter_tido_horario_de_verao_e_avisa(self):
        r = lai.calcular(FEDERAL, calendario(), {'data': '2018-03-05', 'hora': '10:00'})
        self.assertIn('fuso_anterior_a_2019', codigos(r['avisos']))


class CalendarioTest(unittest.TestCase):
    def test_a_tabela_de_2026_confere_com_a_portaria_mgi_11460_2025(self):
        nacionais = FERIADOS['nacionais']['2026']['dias']
        self.assertEqual([d['data'] for d in nacionais], ['2026-01-01', '2026-04-03', '2026-04-21', '2026-05-01', '2026-09-07',
                                                          '2026-10-12', '2026-11-02', '2026-11-15', '2026-11-20', '2026-12-25'])
        facultativos = FERIADOS['pontos_facultativos_federais']['2026']['dias']
        self.assertEqual([d['data'] for d in facultativos], ['2026-02-16', '2026-02-17', '2026-02-18', '2026-04-20', '2026-06-04',
                                                             '2026-06-05', '2026-10-30', '2026-12-24', '2026-12-31'])
        parciais = {d['data']: d['parcial'] for d in facultativos if d['parcial']}
        self.assertEqual(parciais, {'2026-02-18': 'ponto facultativo até as 14 horas', '2026-12-24': 'ponto facultativo após as 13 horas',
                                    '2026-12-31': 'ponto facultativo após as 13 horas'})
        self.assertIn('11.460', FERIADOS['pontos_facultativos_federais']['2026']['portaria']['norma'])

    def test_todo_dia_da_tabela_e_do_ano_certo_e_tem_nome_e_base(self):
        for ano, bloco in FERIADOS['nacionais'].items():
            for dia in bloco['dias']:
                with self.subTest(dia=dia['data']):
                    self.assertTrue(dia['data'].startswith(ano + '-'))
                    self.assertTrue(dia['nome'] and dia['base'])
        for ano, bloco in FERIADOS['pontos_facultativos_federais'].items():
            self.assertTrue(all(d['data'].startswith(ano + '-') for d in bloco['dias']))
            self.assertTrue(bloco['portaria']['url'].startswith('https://www.in.gov.br/'))

    def test_dias_da_semana_de_alguns_dias_conhecidos(self):
        self.assertEqual(date(2026, 4, 3).strftime('%A'), 'Friday')   # Paixão de Cristo
        self.assertEqual(date(2026, 11, 15).strftime('%A'), 'Sunday')  # Proclamação da República cai no domingo em 2026
        self.assertEqual(date(2027, 5, 1).strftime('%A'), 'Saturday')

    def test_motivos_dos_dias_sem_expediente(self):
        cal = calendario()
        self.assertEqual(cal.motivo(date(2026, 3, 7)), 'fim_de_semana')
        self.assertEqual(cal.motivo(date(2026, 9, 7)), 'feriado_nacional')
        self.assertEqual(cal.motivo(date(2026, 6, 4)), 'ponto_facultativo')
        self.assertIsNone(cal.motivo(date(2026, 3, 2)))
        self.assertEqual(cal.nome(date(2026, 6, 4)), 'Corpus Christi')
        self.assertEqual(cal.a_partir_de(date(2026, 6, 4)), date(2026, 6, 8))   # 4 e 5 facultativos, depois o fim de semana
        self.assertEqual(cal.depois_de(date(2026, 3, 2)), date(2026, 3, 3))

    def test_ponto_facultativo_so_vale_no_perfil_que_o_aplica(self):
        mt = perfil_de_mato_grosso()
        self.assertIsNone(lai.montar_calendario(mt, FERIADOS).motivo(date(2026, 6, 4)))
        self.assertEqual(calendario().motivo(date(2026, 6, 4)), 'ponto_facultativo')

    def test_a_pessoa_pode_desmarcar_o_ponto_facultativo_em_que_o_orgao_teve_expediente(self):
        cal = calendario(desmarcados=['2026-06-04'])
        self.assertIsNone(cal.motivo(date(2026, 6, 4)))
        self.assertEqual(cal.motivo(date(2026, 6, 5)), 'ponto_facultativo', 'só o desmarcado muda')
        # Desmarcar um feriado nacional não vale: o que se desmarca é ponto facultativo.
        self.assertEqual(calendario(desmarcados=['2026-09-07']).motivo(date(2026, 9, 7)), 'feriado_nacional')

    def test_a_pessoa_confirma_dias_sem_expediente_que_o_vlado_nao_conhece(self):
        cal = calendario(extras=[{'data': '2026-03-03', 'nome': 'Aniversário da cidade'}])
        self.assertEqual((cal.motivo(date(2026, 3, 3)), cal.nome(date(2026, 3, 3))), ('dia_informado', 'Aniversário da cidade'))
        r = lai.calcular(FEDERAL, cal, {'data': '2026-03-02', 'hora': '19:30'})
        self.assertEqual(r['d0'], '2026-03-04', 'o dia 3 é o próximo dia útil, mas a pessoa disse que não houve expediente')
        for ruim in ({'data': '2026-03-03'}, {'data': 'x', 'nome': 'y'}, {'nome': 'z'}):
            with self.assertRaises(lai.ErroLai):
                calendario(extras=[ruim])

    def test_vencimento_em_ponto_facultativo_parcial_passa_para_o_proximo_dia_util(self):
        # D0 = 04/12 (sexta, antes do corte); 20 dias corridos: 24/12 (véspera do Natal, expediente encerrado às 13h).
        r = lai.calcular(FEDERAL, calendario(), {'data': '2026-12-04', 'hora': '10:00'})
        self.assertEqual((r['resposta']['inicial']['bruta'], r['resposta']['inicial']['data']), ('2026-12-24', '2026-12-28'))
        self.assertEqual((r['resposta']['inicial']['motivo_do_ajuste'], r['resposta']['inicial']['nome_do_dia']),
                         ('ponto_facultativo', 'Véspera do Natal'))  # 25/12 é feriado e 26 e 27 são o fim de semana
        com_expediente = lai.calcular(FEDERAL, calendario(desmarcados=['2026-12-24']), {'data': '2026-12-04', 'hora': '10:00'})
        self.assertEqual(com_expediente['resposta']['inicial']['data'], '2026-12-24')

    def test_ano_sem_tabela_avisa_e_nao_adivinha(self):
        r = lai.calcular(FEDERAL, calendario(), {'data': '2028-03-01', 'hora': '10:00'})
        avisos = {(a['codigo'], a['ano']) for a in r['avisos']}
        self.assertIn(('feriados_nacionais_ausentes', 2028), avisos)
        self.assertIn(('pontos_facultativos_ausentes', 2028), avisos)

    def test_2027_tem_os_feriados_de_lei_mas_a_portaria_dos_pontos_facultativos_ainda_nao_saiu(self):
        r = lai.calcular(FEDERAL, calendario(), {'data': '2027-02-01', 'hora': '10:00'})
        avisos = {a['codigo']: a for a in r['avisos']}
        self.assertIn('portaria_do_ano_pendente', avisos)
        self.assertIn('pontos_facultativos_ausentes', avisos)
        self.assertNotIn('feriados_nacionais_ausentes', avisos)
        self.assertEqual(avisos['pontos_facultativos_ausentes']['ano'], 2027)
        # O perfil que não usa pontos facultativos não reclama da portaria que não aplica.
        mt = perfil_de_mato_grosso()
        sem = lai.calcular(mt, lai.montar_calendario(mt, FERIADOS), {'data': '2027-02-01', 'hora': '10:00'})
        self.assertNotIn('pontos_facultativos_ausentes', codigos(sem['avisos']))

    def test_a_sexta_feira_da_paixao_de_2027_vem_marcada_a_conferir(self):
        paixao = next(d for d in FERIADOS['nacionais']['2027']['dias'] if d['nome'] == 'Paixão de Cristo')
        self.assertEqual((paixao['data'], paixao['a_conferir']), ('2027-03-26', True))


class PortariaAlteradoraEDiasParciaisTest(unittest.TestCase):
    """B1 da Coruja sobre 92fa102: a Portaria MGI 8.821/2026 passou o ponto facultativo do Dia do Servidor para 30/10; a Quarta-Feira de
    Cinzas abre às 14h e tem expediente (art. 66, § 1º), por padrão, num campo do perfil; a Lei 9.093 entra pelo caput do art. 2º."""

    def test_o_dia_do_servidor_e_30_de_outubro_pela_portaria_8821(self):
        cal = calendario()
        self.assertIsNone(cal.motivo(date(2026, 10, 28)), 'quarta-feira, 28/10, voltou a ser dia útil')
        self.assertEqual((cal.motivo(date(2026, 10, 30)), cal.nome(date(2026, 10, 30))),
                         ('ponto_facultativo', 'Dia do Servidor Público federal (transferido de 28/10)'))
        bloco = FERIADOS['pontos_facultativos_federais']['2026']
        alteracao = bloco['alteracoes'][0]
        self.assertEqual((alteracao['norma'], alteracao['publicada_em']), ('Portaria MGI nº 8.821, de 26 de outubro de 2026', '2026-10-27'))
        self.assertIn('30/10', alteracao['o_que'])
        self.assertTrue(alteracao['url'].startswith('https://www.in.gov.br/web/dou/'), 'a fonte é o DOU, não reportagem')
        self.assertFalse({'url_e_secundaria', 'nota'} & set(alteracao))
        dia = next(d for d in bloco['dias'] if d['data'] == '2026-10-30')
        self.assertEqual(dia['alterado_por'], alteracao['norma'])
        self.assertNotIn('2026-10-28', [d['data'] for d in bloco['dias']])

    def test_os_dois_casos_da_coruja_para_o_vencimento(self):
        cal = calendario()
        # D0 em 08/10 (quinta): 20 dias vão a 28/10 (quarta, dia útil), e não a 29/10 como com o ponto facultativo em 28/10.
        r = lai.calcular(FEDERAL, cal, {'data': '2026-10-08', 'hora': '10:00'})
        self.assertEqual((r['d0'], r['resposta']['inicial']['data'], r['resposta']['inicial']['ajustado']), ('2026-10-08', '2026-10-28', False))
        # D0 em 30/09 (quarta): 30 dias vão a 30/10 (ponto facultativo), depois o fim de semana e Finados (02/11): 03/11.
        r = lai.calcular(FEDERAL, cal, {'data': '2026-09-30', 'hora': '10:00'})
        prorrogado = r['resposta']['prorrogado']
        self.assertEqual((r['d0'], prorrogado['bruta'], prorrogado['data'], prorrogado['motivo_do_ajuste'], prorrogado['nome_do_dia']),
                         ('2026-09-30', '2026-10-30', '2026-11-03', 'ponto_facultativo', 'Dia do Servidor Público federal (transferido de 28/10)'))

    def test_quarta_feira_de_cinzas_tem_expediente_por_padrao_com_uma_nota(self):
        cal = calendario()
        parciais = FEDERAL['contagem']['calendario']['parciais']
        self.assertEqual((parciais['abre_depois'], parciais['fecha_cedo']), ('com_expediente', 'sem_expediente'))
        self.assertIsNone(cal.motivo(date(2026, 2, 18)))
        self.assertEqual(cal.motivo(date(2026, 2, 16)), 'ponto_facultativo', 'segunda e terça de Carnaval seguem sem expediente')
        self.assertEqual(cal.motivo(date(2026, 2, 17)), 'ponto_facultativo')
        r = lai.calcular(FEDERAL, cal, {'data': '2026-01-29', 'hora': '10:00'})  # 20 dias: 18/02
        inicial = r['resposta']['inicial']
        self.assertEqual((inicial['bruta'], inicial['data'], inicial['ajustado']), ('2026-02-18', '2026-02-18', False))
        self.assertIn('Quarta-Feira de Cinzas', inicial['nota_do_dia'])
        self.assertIn('conta o dia como de expediente', inicial['nota_do_dia'])
        self.assertIn('confirme o dia como sem expediente', inicial['nota_do_dia'])
        self.assertNotIn('nota_do_dia', lai.calcular(FEDERAL, cal, {'data': '2026-03-02', 'hora': '10:00'})['resposta']['inicial'])

    def test_a_nota_da_cinzas_vem_tambem_quando_o_prazo_cai_no_carnaval_e_termina_na_cinzas(self):
        """D0 em 28/01/2026: 20 dias dão 17/02 (terça de Carnaval, ponto facultativo) e o vencimento passa ao dia útil seguinte, a
        Cinzas (18/02). A nota é do dia em que o prazo termina, não do dia bruto."""
        r = lai.calcular(FEDERAL, calendario(), {'data': '2026-01-28', 'hora': '10:00'})
        inicial = r['resposta']['inicial']
        self.assertEqual((inicial['bruta'], inicial['data'], inicial['ajustado'], inicial['motivo_do_ajuste']),
                         ('2026-02-17', '2026-02-18', True, 'ponto_facultativo'))
        self.assertIn('Quarta-Feira de Cinzas', inicial['nota_do_dia'])
        self.assertIn('confirme o dia como sem expediente', inicial['nota_do_dia'])

    def test_a_pessoa_marca_a_quarta_feira_de_cinzas_como_sem_expediente_se_o_orgao_fechou(self):
        cal = calendario(extras=[{'data': '2026-02-18', 'nome': 'Órgão fechado'}])
        self.assertEqual(cal.motivo(date(2026, 2, 18)), 'dia_informado')
        self.assertIsNone(cal.nota(date(2026, 2, 18)))
        inicial = lai.calcular(FEDERAL, cal, {'data': '2026-01-29', 'hora': '10:00'})['resposta']['inicial']
        self.assertEqual((inicial['data'], inicial['motivo_do_ajuste'], 'nota_do_dia' in inicial), ('2026-02-19', 'dia_informado', False))

    def test_o_dono_troca_a_regra_no_campo_do_perfil(self):
        contrario = deepcopy(FEDERAL)
        contrario['contagem']['calendario']['parciais']['abre_depois'] = 'sem_expediente'
        cal = lai.montar_calendario(contrario, FERIADOS)
        self.assertEqual(cal.motivo(date(2026, 2, 18)), 'ponto_facultativo')
        inicial = lai.calcular(contrario, cal, {'data': '2026-01-29', 'hora': '10:00'})['resposta']['inicial']
        self.assertEqual((inicial['data'], inicial['motivo_do_ajuste'], 'nota_do_dia' in inicial), ('2026-02-19', 'ponto_facultativo', False))
        self.assertNotEqual(lai.hash_do_perfil(contrario), lai.hash_do_perfil(FEDERAL))
        sem_campo = deepcopy(FEDERAL)
        del sem_campo['contagem']['calendario']['parciais']  # sem o campo, todo dia parcial é dia sem expediente, como antes
        self.assertEqual(lai.montar_calendario(sem_campo, FERIADOS).motivo(date(2026, 2, 18)), 'ponto_facultativo')

    def test_24_e_31_de_dezembro_seguem_sem_expediente(self):
        cal = calendario()
        self.assertEqual((cal.motivo(date(2026, 12, 24)), cal.motivo(date(2026, 12, 31))), ('ponto_facultativo', 'ponto_facultativo'))
        # D0 em 11/12: o 20º dia é 31/12; depois vêm o feriado de 1º/01 e o fim de semana: 04/01/2027.
        inicial = lai.calcular(FEDERAL, cal, {'data': '2026-12-11', 'hora': '10:00'})['resposta']['inicial']
        self.assertEqual((inicial['bruta'], inicial['data'], inicial['nome_do_dia']), ('2026-12-31', '2027-01-04', 'Véspera do Ano Novo'))

    def test_o_campo_do_perfil_so_aceita_os_dois_valores(self):
        for ruim in ({'abre_depois': 'talvez'}, {'fecha_cedo': 1}, {'inventado': 'com_expediente'}, 'x'):
            perfil = deepcopy(FEDERAL)
            perfil['contagem']['calendario']['parciais'] = ruim
            with self.subTest(ruim=ruim), self.assertRaises(lai.ErroLai):
                lai.validar_perfil(perfil)

    def test_a_lei_9093_entra_pelo_caput_do_art_2o(self):
        paixao = next(d for d in FERIADOS['nacionais']['2026']['dias'] if d['nome'] == 'Paixão de Cristo')
        self.assertIn('art. 2º, caput', paixao['base'])
        self.assertNotIn('parágrafo único', paixao['base'])


class ProrrogacaoTest(unittest.TestCase):
    def test_prorrogacao_comunicada_no_21_dia_gera_aviso_sem_decidir_qual_vale(self):
        d0 = date(2026, 12, 10)  # o 20º dia é 30/12 (quarta)
        avisos = lai.conferir_prorrogacao(FEDERAL, calendario(), d0, {'comunicada_em': '2026-12-31', 'justificativa': True})
        self.assertEqual(codigos(avisos), ['prorrogacao_depois_do_prazo'])
        self.assertIn('art. 16', avisos[0]['texto'])
        self.assertIn('não decide qual vale', avisos[0]['texto'])
        self.assertIn('30/12/2026', avisos[0]['texto'])

    def test_prorrogacao_no_ultimo_dia_do_prazo_inicial_nao_avisa(self):
        self.assertEqual(lai.conferir_prorrogacao(FEDERAL, calendario(), date(2026, 12, 10), {'comunicada_em': '2026-12-30', 'justificativa': True}), [])

    def test_prorrogacao_sem_justificativa_avisa_a_exigencia_da_lai(self):
        avisos = lai.conferir_prorrogacao(FEDERAL, calendario(), date(2026, 12, 10), {'comunicada_em': '2026-12-20', 'justificativa': False})
        self.assertEqual(codigos(avisos), ['prorrogacao_sem_justificativa'])
        self.assertIn('art. 11, § 2º', avisos[0]['texto'])

    def test_na_cadeia_o_vencimento_original_fica_vencido_e_o_prorrogado_alegado(self):
        eventos = [protocolo('2026-12-10'), {'tipo': 'prorrogacao', 'comunicada_em': '2026-12-31', 'justificativa': True}]
        r = lai.avaliar(FEDERAL, calendario(), eventos, '2027-01-05')['cadeias'][0]['etapas'][0]
        self.assertEqual(r['vencimento_inicial']['situacao'], 'vencido')
        self.assertEqual((r['vencimento_prorrogado']['estado'], r['vencimento_prorrogado']['data']), ('alegado', '2027-01-11'))
        self.assertEqual(codigos(r['prorrogacao']['avisos']), ['prorrogacao_depois_do_prazo'])
        self.assertEqual(r['estado'], 'aguardando', 'o prorrogado alegado ainda não venceu em 05/01')


class AvisosDaRespostaTest(unittest.TestCase):
    EVENTOS = [protocolo('2026-12-10')]  # a resposta vence em 30/12

    def avisos(self, hoje, eventos=None):
        return lai.avaliar(FEDERAL, calendario(), eventos or self.EVENTOS, hoje)['avisos']

    def test_cinco_dias_antes_um_dia_antes_e_no_dia(self):
        cinco = [a for a in self.avisos('2026-12-25') if a['codigo'] == 'resposta_vence']
        self.assertEqual([(a['dias'], a['nivel']) for a in cinco], [(5, 'info')])
        um = [a for a in self.avisos('2026-12-29') if a['codigo'] == 'resposta_vence']
        self.assertEqual([(a['dias'], a['nivel']) for a in um], [(1, 'atencao')])
        dia = [a for a in self.avisos('2026-12-30') if a['codigo'] == 'resposta_vence']
        self.assertEqual([(a['dias'], a['nivel']) for a in dia], [(0, 'atencao')])
        self.assertIn('vence hoje', dia[0]['texto'])
        self.assertEqual([a for a in self.avisos('2026-12-26') if a['codigo'] == 'resposta_vence'], [], 'só nos três dias')

    def test_vencida_sem_resposta_registrada_diz_a_instancia_cabivel(self):
        vencido = [a for a in self.avisos('2026-12-31') if a['codigo'] == 'resposta_vencida']
        self.assertEqual(len(vencido), 1)
        self.assertEqual(vencido[0]['nivel'], 'vencido')
        self.assertIn('Vencido sem resposta registrada', vencido[0]['texto'])
        self.assertIn('Lei 12.527/2011; Decreto 7.724/2012 (art. 11, § 1º; art. 15, § 1º)', vencido[0]['texto'])
        self.assertIn('reclamação por omissão', vencido[0]['texto'])
        self.assertIn('09/01/2027', vencido[0]['texto'])  # a janela abre no 30º dia
        sem_omissao = perfil_de_mato_grosso()
        texto = lai.avaliar(sem_omissao, lai.montar_calendario(sem_omissao, FERIADOS), self.EVENTOS, '2026-12-31')['avisos']
        self.assertIn('consulte o regulamento', [a for a in texto if a['codigo'] == 'resposta_vencida'][0]['texto'])

    def test_com_resposta_registrada_nao_ha_aviso_de_prazo(self):
        eventos = [*self.EVENTOS, {'tipo': 'resposta', 'resposta': 'concedida', 'ciencia_em': '2026-12-20'}]
        self.assertEqual([a for a in self.avisos('2026-12-31', eventos) if a['codigo'].startswith('resposta_')], [])

    def test_prorrogada_o_aviso_acompanha_o_vencimento_alegado(self):
        eventos = [*self.EVENTOS, {'tipo': 'prorrogacao', 'comunicada_em': '2026-12-20', 'justificativa': True}]
        self.assertEqual([a['dias'] for a in self.avisos('2027-01-06', eventos) if a['codigo'] == 'resposta_vence'], [5])  # 11/01 - 5
        self.assertEqual([a for a in self.avisos('2026-12-31', eventos) if a['codigo'] == 'resposta_vencida'], [])


class ReclamacaoPorOmissaoTest(unittest.TestCase):
    EVENTOS = [protocolo('2026-12-10')]  # D0 10/12; a janela abre em 09/01 e fecha em 19/01

    def etapa(self, hoje, eventos=None):
        return lai.avaliar(FEDERAL, calendario(), eventos or self.EVENTOS, hoje)['cadeias'][0]['etapas'][1]

    def test_a_janela_abre_no_30_dia_e_fecha_10_dias_depois(self):
        etapa = self.etapa('2026-12-31')
        self.assertEqual((etapa['id'], etapa['estado'], etapa['abre'], etapa['fecha']), ('reclamacao', 'a_abrir', '2027-01-09', '2027-01-19'))
        self.assertEqual(self.etapa('2027-01-08')['estado'], 'a_abrir')
        aberta = self.etapa('2027-01-09')
        self.assertEqual((aberta['estado'], aberta['dias_restantes']), ('aberta', 10))
        self.assertEqual(self.etapa('2027-01-19')['dias_restantes'], 0)
        self.assertEqual(self.etapa('2027-01-20')['estado'], 'perdida')

    def test_o_30_dia_em_dia_sem_expediente_diz_o_primeiro_dia_util_sem_mudar_a_janela(self):
        # D0 em 04/12 (sexta, 18h10): o 30º dia é 03/01/2027, domingo; a janela fecha 10 dias depois do 30º dia, em 13/01.
        r = lai.calcular(FEDERAL, calendario(), {'data': '2026-12-04', 'hora': '18:10'})['reclamacao_por_omissao']
        self.assertEqual((r['abre'], r['abre_util'], r['fecha']['data']), ('2027-01-03', '2027-01-04', '2027-01-13'))
        etapa = lai.avaliar(FEDERAL, calendario(), [protocolo('2026-12-04', hora='18:10')], '2026-12-23')['cadeias'][0]['etapas'][1]
        self.assertEqual((etapa['abre'], etapa['abre_util'], etapa['fecha']), ('2027-01-03', '2027-01-04', '2027-01-13'))
        # Com o 30º dia em dia útil não há abre_util: 10/12 + 30 = 09/01 é sábado; 07/12 + 30 = 06/01 é quarta.
        quarta = lai.calcular(FEDERAL, calendario(), {'data': '2026-12-04', 'hora': '20:10'})['reclamacao_por_omissao']
        self.assertEqual((quarta['abre'], quarta['fecha']['data'], 'abre_util' in quarta), ('2027-01-06', '2027-01-18', False))

    def test_avisa_que_a_resposta_nao_esta_registrada_quando_a_janela_abre(self):
        avisos = lai.avaliar(FEDERAL, calendario(), self.EVENTOS, '2027-01-12')['avisos']
        aberta = [a for a in avisos if a['codigo'] == 'janela_reclamacao_aberta']
        self.assertEqual(len(aberta), 1)
        self.assertIn('a resposta ainda não está registrada', aberta[0]['texto'])
        self.assertIn('art. 22', aberta[0]['texto'])
        perdida = [a for a in lai.avaliar(FEDERAL, calendario(), self.EVENTOS, '2027-01-25')['avisos'] if a['codigo'] == 'janela_reclamacao_perdida']
        self.assertEqual(len(perdida), 1)

    def test_reclamacao_apresentada_decide_em_5_dias_e_infrutifera_abre_a_cgu(self):
        eventos = [*self.EVENTOS, {'tipo': 'reclamacao', 'apresentada_em': '2027-01-12'}]
        etapa = self.etapa('2027-01-13', eventos)
        self.assertEqual((etapa['estado'], etapa['decisao_vence']['data']), ('apresentada', '2027-01-18'))  # 17/01 é domingo
        vencida = lai.avaliar(FEDERAL, calendario(), eventos, '2027-01-19')
        self.assertIn('reclamacao_decisao_vencida', codigos(vencida['avisos']))
        decidida = [*eventos, {'tipo': 'decisao', 'instancia': 'reclamacao', 'ciencia_em': '2027-01-18', 'resultado': 'infrutifera'}]
        cadeia = lai.avaliar(FEDERAL, calendario(), decidida, '2027-01-20')['cadeias'][0]
        self.assertEqual([e['id'] for e in cadeia['etapas']], ['resposta', 'reclamacao', 'cgu'])
        self.assertEqual((cadeia['etapas'][2]['abre'], cadeia['etapas'][2]['fecha'], cadeia['etapas'][2]['estado']), ('2027-01-18', '2027-01-28', 'aberta'))

    def test_reclamacao_fora_da_janela_e_apontada_sem_decidir(self):
        eventos = [*self.EVENTOS, {'tipo': 'reclamacao', 'apresentada_em': '2026-12-20'}]  # antes do 30º dia
        self.assertIn('reclamacao_fora_da_janela', codigos(lai.avaliar(FEDERAL, calendario(), eventos, '2027-01-02')['avisos']))

    def test_reclamacao_depois_do_corte_conta_como_do_dia_util_seguinte(self):
        eventos = [*self.EVENTOS, {'tipo': 'reclamacao', 'apresentada_em': '2027-01-15', 'hora': '21:00'}]  # sexta, depois das 19h
        self.assertEqual(self.etapa('2027-01-16', eventos)['apresentada_em'], '2027-01-18')  # segunda


class CadeiaFederalTest(unittest.TestCase):
    """Do pedido de 02/03/2026 (segunda) até o CMRI, passando pelas duas instâncias e pela CGU."""
    EVENTOS = [
        protocolo('2026-03-02'),
        {'tipo': 'resposta', 'resposta': 'negada', 'ciencia_em': '2026-03-20'},
        {'tipo': 'recurso', 'instancia': 'primeira', 'apresentado_em': '2026-03-25'},
        {'tipo': 'decisao', 'instancia': 'primeira', 'ciencia_em': '2026-03-31', 'resultado': 'negado'},
        {'tipo': 'recurso', 'instancia': 'segunda', 'apresentado_em': '2026-04-08', 'recebido_em': '2026-04-09'},
        {'tipo': 'decisao', 'instancia': 'segunda', 'ciencia_em': '2026-04-15', 'resultado': 'negado'},
        {'tipo': 'recurso', 'instancia': 'cgu', 'apresentado_em': '2026-04-24'},
        {'tipo': 'decisao', 'instancia': 'cgu', 'ciencia_em': '2026-05-04', 'resultado': 'negado'},
        {'tipo': 'recurso', 'instancia': 'cmri', 'apresentado_em': '2026-05-12'},
    ]

    def cadeia(self, eventos=None, hoje='2026-05-13'):
        return lai.avaliar(FEDERAL, calendario(), eventos or self.EVENTOS, hoje)['cadeias'][0]

    def test_a_cadeia_completa_etapa_por_etapa(self):
        cadeia = self.cadeia()
        etapas = {e['id']: e for e in cadeia['etapas']}
        self.assertEqual([e['id'] for e in cadeia['etapas']], ['resposta', 'primeira', 'segunda', 'cgu', 'cmri'])
        self.assertEqual(etapas['resposta']['resposta'], {'tipo': 'negada', 'ciencia_em': '2026-03-20'})
        # 1ª instância: 10 dias da ciência (20/03 -> 30/03); decisão em 5 dias da apresentação (25/03 -> 30/03).
        self.assertEqual((etapas['primeira']['abre'], etapas['primeira']['fecha'], etapas['primeira']['decisao_vence']['data']),
                         ('2026-03-20', '2026-03-30', '2026-03-30'))
        # 2ª: 31/03 -> 10/04 (a Paixão, 03/04, conta); a decisão conta do recebimento (09/04 -> 14/04).
        self.assertEqual((etapas['segunda']['abre'], etapas['segunda']['fecha'], etapas['segunda']['decisao_vence']['data']),
                         ('2026-03-31', '2026-04-10', '2026-04-14'))
        # CGU: 15/04 -> 25/04 (sábado) passa para 27/04; decisão em 5 dias da apresentação (24/04 -> 29/04).
        self.assertEqual((etapas['cgu']['fecha'], etapas['cgu']['decisao_vence']['data']), ('2026-04-27', '2026-04-29'))
        self.assertEqual(etapas['cgu']['decisao']['resultado'], 'negado')
        # CMRI: 04/05 -> 14/05; sem data de decisão.
        self.assertEqual((etapas['cmri']['abre'], etapas['cmri']['fecha'], etapas['cmri']['estado']), ('2026-05-04', '2026-05-14', 'apresentado'))
        self.assertEqual(cadeia['estado'], 'apresentado')

    def test_cmri_sem_data_calculavel_e_pede_a_data_de_autuacao(self):
        decisao = {e['id']: e for e in self.cadeia()['etapas']}['cmri']['decisao']
        self.assertEqual(decisao['estado'], 'sem_data_calculavel')
        self.assertIn('cerca de três meses depois da autuação', decisao['texto'])
        self.assertIn('Informe a data de autuação', decisao['texto'])
        self.assertEqual(decisao['pendente'], ['autuada_em'])
        eventos = [*self.EVENTOS[:-1], {**self.EVENTOS[-1], 'autuada_em': '2026-05-18'}]
        informada = {e['id']: e for e in self.cadeia(eventos)['etapas']}['cmri']['decisao']
        self.assertEqual((informada['pendente'], informada['autuada_em']), ([], '2026-05-18'))
        self.assertNotIn('decisao_vence', {e['id']: e for e in self.cadeia(eventos)['etapas']}['cmri'], 'nenhuma data de decisão é inventada')
        self.assertIn('art. 50', informada['norma'])

    def test_na_cgu_o_prazo_legal_e_a_pratica_declarada_ficam_lado_a_lado(self):
        cgu = {e['id']: e for e in self.cadeia()['etapas']}['cgu']
        self.assertEqual(cgu['prazo_legal'], {'recorrer_dias': 10, 'decidir_dias': 5})
        self.assertEqual(cgu['pratica_declarada']['dias'], 60)
        self.assertIn('declara levar até 60 dias', cgu['pratica_declarada']['texto'])
        self.assertIn('art. 23', cgu['decisao_vence']['norma'])
        sem = {e['id']: e for e in self.cadeia()['etapas']}['primeira']
        self.assertNotIn('pratica_declarada', sem)

    def test_o_aviso_de_atraso_da_cgu_usa_o_prazo_legal_com_a_nota_da_pratica(self):
        eventos = self.EVENTOS[:7]  # a CGU recebeu o recurso em 24/04 e ainda não decidiu
        avisos = lai.avaliar(FEDERAL, calendario(), eventos, '2026-05-02')['avisos']
        vencida = [a for a in avisos if a['codigo'] == 'decisao_vencida']
        self.assertEqual(len(vencida), 1)
        self.assertEqual(vencida[0]['data'], '2026-04-29')
        self.assertIn('prazo de 5 dias', vencida[0]['texto'])
        self.assertIn('venceu em 29/04/2026 sem decisão registrada', vencida[0]['texto'])
        self.assertIn('até 60 dias corridos', vencida[0]['texto'])

    def test_decisao_vencida_sem_registro_libera_a_instancia_seguinte_sem_estimar_prazo(self):
        eventos = self.EVENTOS[:3]  # a 1ª instância não decidiu até 30/03
        cadeia = self.cadeia(eventos, hoje='2026-03-31')
        self.assertEqual([e['id'] for e in cadeia['etapas']], ['resposta', 'primeira', 'segunda'])
        self.assertEqual(cadeia['etapas'][1]['estado'], 'prazo_legal_vencido')
        segunda = cadeia['etapas'][2]
        self.assertEqual((segunda['estado'], segunda['pendente']), ('disponivel_por_vencimento', ['ciencia_em']))
        self.assertNotIn('abre', segunda)
        self.assertNotIn('fecha', segunda)

    def test_decisao_provida_encerra_a_cadeia(self):
        eventos = [*self.EVENTOS[:3], {'tipo': 'decisao', 'instancia': 'primeira', 'ciencia_em': '2026-03-31', 'resultado': 'provido'}]
        self.assertEqual([e['id'] for e in self.cadeia(eventos)['etapas']], ['resposta', 'primeira'])

    def test_resposta_parcial_trata_como_negativa_e_abre_a_janela(self):
        eventos = [protocolo('2026-03-02'), {'tipo': 'resposta', 'resposta': 'parcial', 'ciencia_em': '2026-03-20'}]
        self.assertEqual([e['id'] for e in self.cadeia(eventos, '2026-03-21')['etapas']], ['resposta', 'primeira'])
        nao_possui = [protocolo('2026-03-02'), {'tipo': 'resposta', 'resposta': 'nao_possui', 'ciencia_em': '2026-03-20'}]
        self.assertEqual(self.cadeia(nao_possui, '2026-03-21')['etapas'][1]['estado'], 'aberta')

    def test_resposta_concedida_nao_abre_recurso(self):
        eventos = [protocolo('2026-03-02'), {'tipo': 'resposta', 'resposta': 'concedida', 'ciencia_em': '2026-03-20'}]
        self.assertEqual([e['id'] for e in self.cadeia(eventos, '2026-03-21')['etapas']], ['resposta'])

    def test_recurso_apresentado_depois_do_corte_conta_do_dia_util_seguinte(self):
        eventos = [*self.EVENTOS[:2], {'tipo': 'recurso', 'instancia': 'primeira', 'apresentado_em': '2026-03-27', 'hora': '20:00'}]  # sexta
        primeira = self.cadeia(eventos, '2026-03-28')['etapas'][1]
        self.assertEqual((primeira['apresentado_em'], primeira['decisao_vence']['data']), ('2026-03-30', '2026-04-06'))  # 30/03 + 5 = 04/04 (sáb) -> 06/04 (seg, depois do domingo)


class JanelaDeRecursoTest(unittest.TestCase):
    BASE = [protocolo('2026-03-02'), {'tipo': 'resposta', 'resposta': 'negada', 'ciencia_em': '2026-03-20'}]  # a janela vai até 30/03

    def primeira(self, hoje, eventos=None):
        return lai.avaliar(FEDERAL, calendario(), eventos or self.BASE, hoje)['cadeias'][0]['etapas'][1]

    def avisos(self, hoje):
        return [a for a in lai.avaliar(FEDERAL, calendario(), self.BASE, hoje)['avisos'] if a['codigo'].startswith('janela_recurso')]

    def test_contagem_regressiva_desde_o_primeiro_dia_com_aviso_no_penultimo_e_no_ultimo(self):
        primeiro = self.avisos('2026-03-20')
        self.assertEqual([(a['dias'], a['nivel']) for a in primeiro], [(10, 'info')])
        self.assertEqual([(a['dias'], a['nivel']) for a in self.avisos('2026-03-25')], [(5, 'info')])
        self.assertEqual([(a['dias'], a['nivel']) for a in self.avisos('2026-03-29')], [(1, 'atencao')])  # penúltimo dia
        ultimo = self.avisos('2026-03-30')
        self.assertEqual([(a['dias'], a['nivel']) for a in ultimo], [(0, 'atencao')])
        self.assertIn('último dia', ultimo[0]['texto'])
        self.assertIn('art. 21', ultimo[0]['texto'])

    def test_janela_perdida_diz_que_a_cgu_orienta_refazer_o_pedido(self):
        etapa = self.primeira('2026-03-31')
        self.assertEqual(etapa['estado'], 'perdida')
        avisos = self.avisos('2026-03-31')
        self.assertEqual([(a['codigo'], a['nivel'], a['texto']) for a in avisos],
                         [('janela_recurso_perdida', 'vencido', 'Prazo de recurso perdido; a CGU orienta refazer o pedido.')])

    def test_ciencia_ausente_deixa_o_prazo_pendente_e_sem_estimativa(self):
        eventos = [protocolo('2026-03-02'), {'tipo': 'resposta', 'resposta': 'negada'}]
        etapa = self.primeira('2026-04-15', eventos)
        self.assertEqual((etapa['estado'], etapa['pendente']), ('pendente_de_data_de_ciencia', ['ciencia_em']))
        for campo in ('abre', 'fecha', 'decisao_vence'):
            self.assertNotIn(campo, etapa)
        self.assertEqual([a for a in lai.avaliar(FEDERAL, calendario(), eventos, '2026-04-15')['avisos'] if a['codigo'].startswith('janela_')], [])

    def test_ciencia_da_decisao_anterior_ausente_deixa_a_instancia_seguinte_pendente(self):
        eventos = [*self.BASE, {'tipo': 'recurso', 'instancia': 'primeira', 'apresentado_em': '2026-03-25'},
                   {'tipo': 'decisao', 'instancia': 'primeira', 'resultado': 'negado'}]
        segunda = lai.avaliar(FEDERAL, calendario(), eventos, '2026-04-10')['cadeias'][0]['etapas'][2]
        self.assertEqual((segunda['id'], segunda['estado'], segunda['pendente']), ('segunda', 'pendente_de_data_de_ciencia', ['ciencia_em']))

    def test_recurso_apresentado_fora_da_janela_e_apontado_sem_decidir(self):
        eventos = [*self.BASE, {'tipo': 'recurso', 'instancia': 'primeira', 'apresentado_em': '2026-04-02'}]
        avisos = lai.avaliar(FEDERAL, calendario(), eventos, '2026-04-03')['avisos']
        fora = [a for a in avisos if a['codigo'] == 'recurso_fora_da_janela']
        self.assertEqual(len(fora), 1)
        self.assertIn('O Vlado não decide se vale', fora[0]['texto'])

    def test_o_cumprimento_encerra_e_cala_os_avisos(self):
        eventos = [*self.BASE, {'tipo': 'cumprimento', 'em': '2026-03-22'}]
        r = lai.avaliar(FEDERAL, calendario(), eventos, '2026-03-30')
        self.assertEqual(r['cadeias'][0]['estado'], 'cumprido')
        self.assertEqual([a for a in r['avisos'] if a['codigo'].startswith(('janela_', 'resposta_'))], [])


class ReencaminhamentoTest(unittest.TestCase):
    def test_o_orgao_que_recebe_o_pedido_abre_um_novo_d0_ligado_ao_pedido_original(self):
        eventos = [protocolo('2026-03-02'), {'tipo': 'resposta', 'resposta': 'reencaminhada', 'ciencia_em': '2026-03-10'},
                   {'tipo': 'reencaminhamento', 'novo_orgao': 'Ministério da Fazenda', 'recebido_em': '2026-03-13'}]
        r = lai.avaliar(FEDERAL, calendario(), eventos, '2026-03-16')
        self.assertEqual(len(r['cadeias']), 2)
        antes, depois = r['cadeias']
        self.assertEqual(antes['reencaminhado_para'], {'novo_orgao': 'Ministério da Fazenda', 'recebido_em': '2026-03-13'})
        self.assertEqual((depois['d0'], depois['etapas'][0]['vencimento_inicial']['data']), ('2026-03-13', '2026-04-02'))
        self.assertEqual(r['avisos'], depois['avisos'], 'os avisos são os da cadeia em curso')

    def test_reencaminhamento_em_dia_sem_expediente_conta_do_proximo_dia_util(self):
        eventos = [protocolo('2026-03-02'), {'tipo': 'resposta', 'resposta': 'reencaminhada', 'ciencia_em': '2026-03-10'},
                   {'tipo': 'reencaminhamento', 'novo_orgao': 'Outro órgão', 'recebido_em': '2026-03-14'}]  # sábado
        self.assertEqual(lai.avaliar(FEDERAL, calendario(), eventos, '2026-03-16')['cadeias'][1]['d0'], '2026-03-16')


class EntesSemOuComOutroPerfilTest(unittest.TestCase):
    def test_ente_sem_perfil_nao_calcula_recurso_e_pede_os_prazos(self):
        for ente in ('estado-do-nada', 'tribunal-de-contas-x', '../federal-executivo', '', None):
            with self.subTest(ente=ente), self.assertRaises(lai.SemPerfil) as erro:
                lai.carregar_perfil(ente)
            self.assertIn('Regulamento não cadastrado', str(erro.exception))
            self.assertIn('não calcula recurso', str(erro.exception))

    def test_so_o_perfil_federal_esta_habilitado_em_modelos(self):
        self.assertEqual([p['id'] for p in lai.listar_perfis()], ['federal-executivo'])
        resumo = lai.listar_perfis()[0]
        self.assertEqual([i['id'] for i in resumo['instancias']], ['primeira', 'segunda', 'cgu', 'cmri'])
        self.assertEqual(resumo['sha256'], lai.hash_do_perfil(FEDERAL))

    def test_perfil_de_mato_grosso_sem_instancia_hierarquica_e_com_20_dias_para_a_comissao(self):
        mt = perfil_de_mato_grosso()
        cal = lai.montar_calendario(mt, FERIADOS)
        eventos = [protocolo('2026-03-02', hora=None), {'tipo': 'resposta', 'resposta': 'negada', 'ciencia_em': '2026-03-20'},
                   {'tipo': 'recurso', 'instancia': 'controladoria', 'apresentado_em': '2026-03-25'},
                   {'tipo': 'decisao', 'instancia': 'controladoria', 'ciencia_em': '2026-03-31', 'resultado': 'negado'}]
        cadeia = lai.avaliar(mt, cal, eventos, '2026-04-02')['cadeias'][0]
        self.assertEqual([e['id'] for e in cadeia['etapas']], ['resposta', 'controladoria', 'comissao'])
        self.assertNotIn('primeira', [e['id'] for e in cadeia['etapas']])
        comissao = cadeia['etapas'][2]
        self.assertEqual((comissao['abre'], comissao['fecha'], comissao['prazo_legal']['recorrer_dias']), ('2026-03-31', '2026-04-20', 20))
        sem_resposta = lai.avaliar(mt, cal, [protocolo('2026-03-02', hora=None)], '2026-04-10')['cadeias'][0]
        self.assertEqual([e['id'] for e in sem_resposta['etapas']], ['resposta'], 'sem regra própria de omissão, o perfil não inventa a federal')

    def test_perfil_do_municipio_de_sao_paulo_conta_do_primeiro_dia_util_subsequente(self):
        sp = perfil_do_municipio_de_sao_paulo()
        cal = lai.montar_calendario(sp, FERIADOS)
        # Ciência na sexta, 20/03: o marco é a segunda, 23/03 (dia 1); 10 dias vão até 01/04.
        self.assertEqual(lai.fim_do_prazo(sp, cal, '2026-03-20', 10)['data'], '2026-04-01')
        # No federal (dia seguinte), os mesmos 10 dias vão até 30/03.
        self.assertEqual(lai.fim_do_prazo(FEDERAL, calendario(), '2026-03-20', 10)['data'], '2026-03-30')
        # Ciência na quarta, 18/03: o marco é quinta, 19/03; até 28/03 (sábado) -> segunda, 30/03.
        r = lai.fim_do_prazo(sp, cal, '2026-03-18', 10)
        self.assertEqual((r['bruta'], r['data'], r['motivo_do_ajuste']), ('2026-03-28', '2026-03-30', 'fim_de_semana'))

    def test_o_perfil_fixture_sem_corte_nao_mexe_na_data_base_por_hora(self):
        sp = perfil_do_municipio_de_sao_paulo()
        r = lai.calcular(sp, lai.montar_calendario(sp, FERIADOS), {'data': '2026-03-02', 'hora': '23:30'})
        self.assertEqual((r['d0'], r['movido']), ('2026-03-02', False))
        sabado = lai.calcular(sp, lai.montar_calendario(sp, FERIADOS), {'data': '2026-03-07'})
        self.assertEqual(sabado['d0'], '2026-03-09', 'em dia sem expediente a data-base ainda passa ao dia útil')


class VersaoDoPerfilTest(unittest.TestCase):
    def base_com_duas_versoes(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        destino = Path(pasta.name) / 'perfis/federal-executivo'
        destino.mkdir(parents=True)
        antiga = deepcopy(FEDERAL)
        nova = deepcopy(FEDERAL)
        nova['versao'] = '2027-02-01'
        nova['resposta']['prazo']['dias'] = 25  # só para a diferença aparecer
        (destino / f'{VERSAO}.json').write_text(json.dumps(antiga, ensure_ascii=False), encoding='utf-8')
        (destino / '2027-02-01.json').write_text(json.dumps(nova, ensure_ascii=False), encoding='utf-8')
        return Path(pasta.name), antiga, nova

    def test_o_pedido_fica_preso_a_versao_do_protocolo_e_mostra_que_ha_versao_nova(self):
        base, antiga, nova = self.base_com_duas_versoes()
        self.assertEqual(lai.carregar_perfil('federal-executivo', base=base)['versao'], '2027-02-01', 'sem versão pedida, a mais nova')
        preso = lai.carregar_perfil('federal-executivo', VERSAO, base=base)
        self.assertEqual(preso['versao'], VERSAO)
        self.assertEqual(lai.versao_mais_nova(preso, base=base), '2027-02-01')
        self.assertIsNone(lai.versao_mais_nova(nova, base=base))
        antes = lai.calcular(preso, calendario(), {'data': '2026-12-10', 'hora': '10:00'})
        depois = lai.calcular(lai.carregar_perfil('federal-executivo', base=base), calendario(), {'data': '2026-12-10', 'hora': '10:00'})
        self.assertEqual(antes['resposta']['inicial']['data'], '2026-12-30')  # 20 dias, como no protocolo
        self.assertEqual(depois['resposta']['inicial']['data'], '2027-01-04')  # 25 dias: 04/01/2027, segunda
        self.assertNotEqual(antes['perfil']['sha256'], depois['perfil']['sha256'])
        self.assertEqual(antes['perfil']['sha256'], lai.hash_do_perfil(antiga), 'o hash identifica o conteúdo do perfil do protocolo')

    def test_perfil_nao_conferido_nao_entra(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        destino = Path(pasta.name) / 'perfis/estado-x'
        destino.mkdir(parents=True)
        rascunho = deepcopy(FEDERAL)
        rascunho.update(id='estado-x', conferido=False)
        (destino / f'{VERSAO}.json').write_text(json.dumps(rascunho, ensure_ascii=False), encoding='utf-8')
        self.assertEqual(lai.listar_perfis(Path(pasta.name)), [])
        with self.assertRaises(lai.SemPerfil):
            lai.carregar_perfil('estado-x', base=pasta.name)
        with self.assertRaises(lai.SemPerfil):
            lai.carregar_perfil('estado-x', VERSAO, base=pasta.name)

    def test_versao_inexistente_ou_malformada_e_sem_perfil(self):
        for versao in ('2020-01-01', '../x', 'hoje', 7):
            with self.subTest(versao=versao), self.assertRaises(lai.SemPerfil):
                lai.carregar_perfil('federal-executivo', versao)


class DadosDoPerfilTest(unittest.TestCase):
    def todos_os_prazos(self, no, caminho=''):
        if isinstance(no, dict):
            if 'dias' in no and 'fonte' in no:
                yield caminho, no
            for chave, valor in no.items():
                yield from self.todos_os_prazos(valor, f'{caminho}/{chave}')
        elif isinstance(no, list):
            for i, valor in enumerate(no):
                yield from self.todos_os_prazos(valor, f'{caminho}[{i}]')

    def test_todo_prazo_do_perfil_federal_traz_norma_artigo_endereco_e_data_de_conferencia(self):
        prazos = list(self.todos_os_prazos(FEDERAL))
        self.assertGreaterEqual(len(prazos), 12)
        for caminho, item in prazos:
            with self.subTest(prazo=caminho):
                f = item['fonte']
                self.assertTrue(f['norma'] and f['artigo'] and f['url'].startswith('https://'))
                self.assertRegex(f['conferida_em'], r'^\d{4}-\d{2}-\d{2}$')

    def test_os_prazos_do_perfil_federal_sao_os_da_lai_e_do_decreto(self):
        self.assertEqual(FEDERAL['resposta']['prazo']['dias'], 20)
        self.assertEqual(FEDERAL['resposta']['prorrogacao']['dias'], 10)
        self.assertEqual((FEDERAL['omissao']['abre_apos']['dias'], FEDERAL['omissao']['prazo']['dias'], FEDERAL['omissao']['decide']['dias']), (30, 10, 5))
        instancias = {i['id']: i for i in FEDERAL['instancias']}
        self.assertEqual([(k, v['recorrer']['dias'], (v['decidir'] or {}).get('dias')) for k, v in instancias.items()],
                         [('primeira', 10, 5), ('segunda', 10, 5), ('cgu', 10, 5), ('cmri', 10, None)])
        corte = FEDERAL['contagem']['data_base']['corte']
        self.assertEqual((corte['hora'], corte['fuso']), ('19:00', 'America/Sao_Paulo'))
        self.assertEqual(instancias['segunda']['decisao_conta_de'], 'recebimento')

    def test_perfil_sem_fonte_ou_com_dado_faltando_e_recusado(self):
        for mudanca in (lambda p: p['resposta']['prazo'].pop('fonte'),
                        lambda p: p['resposta']['prazo']['fonte'].pop('artigo'),
                        lambda p: p['resposta']['prazo']['fonte'].update(url='http://inseguro'),
                        lambda p: p['resposta']['prazo']['fonte'].update(conferida_em='ontem'),
                        lambda p: p['resposta']['prazo'].update(dias=0),
                        lambda p: p['instancias'][0].pop('recorrer'),
                        lambda p: p['instancias'].append(deepcopy(p['instancias'][0])),
                        lambda p: p['instancias'][3].pop('sem_data'),
                        lambda p: p['contagem'].update(tipo_dia='uteis'),
                        lambda p: p['contagem'].update(inicio='quando_der'),
                        lambda p: p['omissao'].update(leva_a='inexistente'),
                        lambda p: p.update(formato=2),
                        lambda p: p['contagem']['data_base']['corte'].update(fuso='Marte/Olimpo')):
            ruim = deepcopy(FEDERAL)
            mudanca(ruim)
            with self.subTest(mudanca=mudanca), self.assertRaises(lai.ErroLai):
                lai.validar_perfil(ruim)

    def test_o_perfil_e_o_hash_sao_estaveis(self):
        self.assertEqual(lai.hash_do_perfil(FEDERAL), lai.hash_do_perfil(deepcopy(FEDERAL)))
        mudado = deepcopy(FEDERAL)
        mudado['resposta']['prazo']['dias'] = 21
        self.assertNotEqual(lai.hash_do_perfil(FEDERAL), lai.hash_do_perfil(mudado))


class LinguagemEEventosTest(unittest.TestCase):
    PALAVRAS_PROIBIDAS = re.compile(r'descumpr|ilícit|ilicit|ilegal|infra[çc]|culp|fraude|negligên', re.I)

    def todos_os_textos(self):
        cal = calendario()
        cenarios = [
            ([protocolo('2026-12-10')], ['2026-12-25', '2026-12-29', '2026-12-30', '2026-12-31', '2027-01-12', '2027-01-25']),
            (CadeiaFederalTest.EVENTOS[:7], ['2026-05-02']),
            (CadeiaFederalTest.EVENTOS[:3], ['2026-03-31']),
            (JanelaDeRecursoTest.BASE, ['2026-03-20', '2026-03-29', '2026-03-30', '2026-03-31']),
            ([protocolo('2026-12-10'), {'tipo': 'prorrogacao', 'comunicada_em': '2026-12-31', 'justificativa': False}], ['2027-01-05']),
            ([protocolo('2026-12-10'), {'tipo': 'reclamacao', 'apresentada_em': '2027-01-12'}], ['2027-01-19'])]
        for eventos, datas in cenarios:
            for hoje in datas:
                resultado = lai.avaliar(FEDERAL, cal, eventos, hoje)
                yield from (a['texto'] for a in resultado['avisos'])
                yield from (a['texto'] for cadeia in resultado['cadeias'] for etapa in cadeia['etapas'] for a in etapa.get('prorrogacao', {}).get('avisos', []))

    def test_nenhum_aviso_diz_que_o_orgao_descumpriu_a_lei_ou_cometeu_ilicito(self):
        textos = list(self.todos_os_textos())
        self.assertGreater(len(textos), 15)
        for texto in textos:
            with self.subTest(texto=texto[:60]):
                self.assertIsNone(self.PALAVRAS_PROIBIDAS.search(texto), texto)

    def test_so_o_vlado_avisa_nada_e_enviado_nem_protocolado(self):
        fonte_do_motor = (Path(__file__).resolve().parents[1] / 'scripts/lai.py').read_text(encoding='utf-8')
        for modulo in ('smtplib', 'urllib', 'requests', 'socket', 'http.client', 'subprocess', 'import os'):
            self.assertNotIn(modulo, fonte_do_motor, f'o motor puro não usa {modulo}')

    def test_eventos_invalidos_sao_recusados(self):
        cal = calendario()
        for eventos in ([], None, [{'tipo': 'resposta', 'resposta': 'negada'}], [protocolo(), protocolo()],
                        [protocolo(), {'tipo': 'inventado'}], [protocolo(), {'tipo': 'resposta', 'resposta': 'talvez'}],
                        [protocolo(), {'tipo': 'decisao', 'instancia': 'primeira', 'resultado': 'quem sabe'}]):
            with self.subTest(eventos=eventos), self.assertRaises(lai.ErroLai):
                lai.avaliar(FEDERAL, cal, eventos, '2026-03-05')

    def test_o_motor_nao_depende_do_relogio_nem_grava_nada(self):
        a = lai.avaliar(FEDERAL, calendario(), [protocolo('2026-12-10')], '2026-12-25')
        b = lai.avaliar(FEDERAL, calendario(), [protocolo('2026-12-10')], '2026-12-25')
        self.assertEqual(a, b)
        agora = datetime(2026, 12, 25, 1, 30, tzinfo=timezone.utc)  # 22h30 de 24/12 em Brasília
        self.assertEqual(lai.hoje_no_sistema(agora), date(2026, 12, 24))

    def test_o_pedido_sem_resposta_nem_prorrogacao_so_tem_a_etapa_da_resposta_antes_da_janela(self):
        r = lai.avaliar(FEDERAL, calendario(), [protocolo('2026-03-02')], '2026-03-05')['cadeias'][0]
        self.assertEqual([e['id'] for e in r['etapas']], ['resposta', 'reclamacao'])
        self.assertEqual((r['etapas'][0]['estado'], r['etapas'][1]['estado']), ('aguardando', 'a_abrir'))
        self.assertEqual(r['etapas'][0]['vencimento_prorrogado']['estado'], 'se_houver_prorrogacao')


if __name__ == '__main__':
    unittest.main()
