"""LAI, entrega B: o que o motor ganhou para a tela do Traço (``docs/design/componentes.md#lai-prazos``).

Prazos que a pessoa informa quando o ente não tem perfil (nunca conferidos pelo Vlado), prazos em dias úteis, suspensão de
prazo com a fonte, e o pedido reencaminhado que nasce com o D0 do recebimento. O motor de ``test_lai.py`` não muda. Sem I/O.
"""
from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import lai

FEDERAL = lai.carregar_perfil('federal-executivo')
FERIADOS = lai.carregar_feriados()
ENTE = {'esfera': 'estadual', 'poder': 'legislativo', 'nome': 'Assembleia Legislativa de Exemplo'}


def informados(**mudancas):
    dados = {'norma': {'nome': 'Resolução 12/2020 da Assembleia', 'artigo': 'arts. 5º a 9º', 'url': 'https://exemplo.leg.br/res12'},
             'resposta_dias': 15, 'prorrogacao_dias': 5, 'tipo_dia': 'uteis', 'inicio': 'dia_seguinte',
             'instancias': [{'nome': 'Mesa Diretora', 'recorrer_dias': 10, 'decidir_dias': 7},
                            {'nome': 'Comissão de Transparência', 'recorrer_dias': 5}]}
    dados.update(mudancas)
    return dados


def perfil(**mudancas):
    return lai.perfil_informado(informados(**mudancas), ENTE, 'Ana Lima', '2026-12-10')


def calendario(p, **opcoes):
    return lai.montar_calendario(p, FERIADOS, **opcoes)


class PerfilInformadoTest(unittest.TestCase):
    def test_o_perfil_informado_nunca_e_conferido_e_diz_quem_o_informou(self):
        p = perfil()
        self.assertEqual((p['conferido'], p['informado_por'], p['id'], p['versao']), (False, 'Ana Lima', 'informado-pela-pessoa', '2026-12-10'))
        self.assertEqual(p['ente'], ENTE)
        self.assertEqual([i['id'] for i in p['instancias']], ['instancia-1', 'instancia-2'])
        # Cada prazo leva a fonte que a pessoa deu, com a data em que ela informou.
        self.assertEqual(p['resposta']['prazo']['fonte'], {'norma': 'Resolução 12/2020 da Assembleia', 'artigo': 'arts. 5º a 9º',
                                                            'url': 'https://exemplo.leg.br/res12', 'conferida_em': '2026-12-10'})
        self.assertEqual(lai.validar_perfil(p), p)

    def test_o_calculo_pelo_perfil_informado_leva_a_marca_de_nao_conferido(self):
        p = perfil()
        r = lai.calcular(p, calendario(p), {'data': '2026-03-02', 'hora': '10:00'})
        self.assertEqual((r['perfil']['conferido'], r['perfil']['informado_por']), (False, 'Ana Lima'))
        self.assertEqual(lai.calcular(FEDERAL, calendario(FEDERAL), {'data': '2026-03-02', 'hora': '10:00'})['perfil']['conferido'], True)
        avaliado = lai.avaliar(p, calendario(p), [{'tipo': 'protocolo', 'data': '2026-03-02'}], '2026-03-05')
        self.assertEqual((avaliado['perfil']['conferido'], avaliado['perfil']['informado_por']), (False, 'Ana Lima'))

    def test_o_vlado_nao_supoe_o_que_a_pessoa_nao_disse(self):
        p = perfil()
        self.assertIsNone(p['contagem']['data_base']['corte'], 'sem hora de corte')
        self.assertEqual(p['contagem']['data_base']['dia_sem_expediente'], 'mesmo_dia')
        self.assertIsNone(p['omissao'], 'sem reclamação por omissão')
        self.assertIsNone(p['recurso_perdido'])
        sem_hora = lai.calcular(p, calendario(p), {'data': '2026-03-07'})  # sábado, sem hora: nada pendente, nada movido
        self.assertEqual((sem_hora['estado'], sem_hora['d0'], sem_hora['movido']), ('calculado', '2026-03-07', False))

    def test_dias_uteis_pulam_fim_de_semana_e_feriado(self):
        p = perfil()
        r = lai.calcular(p, calendario(p), {'data': '2026-03-02', 'hora': '10:00'})  # segunda; 15 dias úteis desde 03/03
        self.assertEqual(r['resposta']['inicial']['data'], '2026-03-23')
        self.assertEqual(r['resposta']['prorrogado']['data'], '2026-03-30')  # 20 dias úteis
        feriado = lai.fim_do_prazo(p, calendario(p), '2026-03-30', 5)  # 31/03, 01/04, 02/04, (03/04 Paixão), 06/04, 07/04
        self.assertEqual((feriado['data'], feriado['ajustado']), ('2026-04-07', False))
        corridos = perfil(tipo_dia='corridos')
        self.assertEqual(lai.fim_do_prazo(corridos, calendario(corridos), '2026-03-02', 15)['data'], '2026-03-17')

    def test_inicio_no_primeiro_dia_util_seguinte_conta_o_marco_como_o_dia_1(self):
        p = perfil(inicio='primeiro_dia_util_seguinte', tipo_dia='corridos')
        # Ciência na sexta, 20/03: o marco é a segunda, 23/03; 10 dias corridos vão até 01/04.
        self.assertEqual(lai.fim_do_prazo(p, calendario(p), '2026-03-20', 10)['data'], '2026-04-01')
        uteis = perfil(inicio='primeiro_dia_util_seguinte')
        self.assertEqual(lai.fim_do_prazo(uteis, calendario(uteis), '2026-03-20', 3)['data'], '2026-03-25')  # 23, 24 e 25

    def test_a_cadeia_com_o_perfil_informado_e_decisao_sem_prazo_vira_sem_data(self):
        p = perfil()
        eventos = [{'tipo': 'protocolo', 'data': '2026-03-02'}, {'tipo': 'resposta', 'resposta': 'negada', 'ciencia_em': '2026-03-24'},
                   {'tipo': 'recurso', 'instancia': 'instancia-1', 'apresentado_em': '2026-03-26'},
                   {'tipo': 'decisao', 'instancia': 'instancia-1', 'ciencia_em': '2026-04-08', 'resultado': 'negado'},
                   {'tipo': 'recurso', 'instancia': 'instancia-2', 'apresentado_em': '2026-04-10'}]
        cadeia = lai.avaliar(p, calendario(p), eventos, '2026-04-13')['cadeias'][0]
        self.assertEqual([e['id'] for e in cadeia['etapas']], ['resposta', 'instancia-1', 'instancia-2'])
        primeira, segunda = cadeia['etapas'][1], cadeia['etapas'][2]
        self.assertEqual((primeira['abre'], primeira['fecha']), ('2026-03-24', '2026-04-08'))  # 10 dias úteis desde 24/03 (a Paixão não conta)
        self.assertEqual(primeira['decisao_vence']['data'], '2026-04-07')  # 7 dias úteis desde 26/03 pulando 03/04
        self.assertEqual(segunda['decisao']['estado'], 'sem_data_calculavel')
        self.assertIn('não traz prazo para esta decisão', segunda['decisao']['texto'])

    def test_dados_invalidos_sao_recusados_com_o_campo(self):
        casos = [
            (dict(norma={'nome': 'x', 'artigo': 'y', 'url': 'http://inseguro.gov.br'}), 'https'),
            (dict(norma={'nome': 'x', 'artigo': 'y'}), 'norma pede nome'),
            (dict(norma={'nome': ' ', 'artigo': 'y', 'url': 'https://a.gov.br'}), 'Nome da norma'),
            (dict(resposta_dias=0), 'Prazo de resposta'),
            (dict(resposta_dias=366), 'Prazo de resposta'),
            (dict(resposta_dias='20'), 'Prazo de resposta'),
            (dict(resposta_dias=True), 'Prazo de resposta'),
            (dict(prorrogacao_dias=-1), 'Prorrogação'),
            (dict(tipo_dia='mensais'), 'tipo de dia'),
            (dict(inicio='quando_der'), 'início da contagem'),
            (dict(instancias=[]), 'de 1 a 8'),
            (dict(instancias=[{'nome': f'i{n}', 'recorrer_dias': 5} for n in range(9)]), 'de 1 a 8'),
            (dict(instancias=[{'nome': 'x', 'recorrer_dias': 0}]), 'Dias para recorrer'),
            (dict(instancias=[{'nome': 'x', 'recorrer_dias': 5, 'decidir_dias': 0}]), 'Dias para decidir'),
            (dict(instancias=[{'nome': 'x', 'recorrer_dias': 5, 'extra': 1}]), 'instância inválida'),
            (dict(instancias=[{'recorrer_dias': 5}]), 'Nome da instância'),
            (dict(inventado=1), 'campos inválidos')]
        for mudanca, trecho in casos:
            with self.subTest(mudanca=mudanca), self.assertRaisesRegex(lai.ErroLai, trecho):
                lai.perfil_informado(informados(**mudanca), ENTE, 'Ana Lima', '2026-12-10')
        for ruim in (None, [], 'x'):
            with self.assertRaises(lai.ErroLai):
                lai.perfil_informado(ruim, ENTE, 'Ana Lima', '2026-12-10')
        with self.assertRaises(lai.ErroLai):
            lai.perfil_informado(informados(), {'esfera': 'estadual'}, 'Ana Lima', '2026-12-10')  # ente incompleto
        with self.assertRaises(lai.ErroLai):
            lai.perfil_informado(informados(), ENTE, '', '2026-12-10')  # sem quem informou
        with self.assertRaises(lai.ErroLai):
            lai.perfil_informado(informados(), ENTE, 'Ana Lima', 'ontem')

    def test_sem_prorrogacao_informada_nao_ha_segundo_vencimento(self):
        p = perfil(prorrogacao_dias=None)
        r = lai.calcular(p, calendario(p), {'data': '2026-03-02'})
        self.assertNotIn('prorrogado', r['resposta'])
        self.assertEqual(lai.avaliar(p, calendario(p), [{'tipo': 'protocolo', 'data': '2026-03-02'}], '2026-03-05')['cadeias'][0]
                         ['etapas'][0].get('vencimento_prorrogado'), None)

    def test_o_hash_do_perfil_informado_muda_com_o_que_a_pessoa_informou(self):
        self.assertEqual(lai.hash_do_perfil(perfil()), lai.hash_do_perfil(perfil()))
        self.assertNotEqual(lai.hash_do_perfil(perfil()), lai.hash_do_perfil(perfil(resposta_dias=16)))


class SuspensaoDePrazoTest(unittest.TestCase):
    FONTE = {'norma': 'Medida Provisória de exemplo', 'url': 'https://exemplo.gov.br/mp'}

    def cal(self, **suspensao):
        return lai.montar_calendario(FEDERAL, FERIADOS, suspensoes=[{'inicio': '2026-03-05', 'fonte': self.FONTE, **suspensao}])

    def test_os_dias_suspensos_nao_contam_no_prazo(self):
        cal = self.cal(fim='2026-03-10')  # seis dias: 05, 06, 07, 08, 09 e 10
        r = lai.fim_do_prazo(FEDERAL, cal, '2026-03-02', 20)
        self.assertEqual((r['bruta'], r['data'], r['dias_suspensos'], r['motivo_do_ajuste']), ('2026-03-28', '2026-03-30', 6, 'fim_de_semana'))
        sem = lai.fim_do_prazo(FEDERAL, lai.montar_calendario(FEDERAL, FERIADOS), '2026-03-02', 20)
        self.assertEqual((sem['data'], 'dias_suspensos' in sem), ('2026-03-23', False), 'sem suspensão a conta de sempre')

    def test_suspensao_fora_do_intervalo_do_prazo_nao_muda_nada(self):
        cal = lai.montar_calendario(FEDERAL, FERIADOS, suspensoes=[{'inicio': '2026-06-01', 'fim': '2026-06-10', 'fonte': self.FONTE}])
        self.assertEqual(lai.fim_do_prazo(FEDERAL, cal, '2026-03-02', 20)['data'], '2026-03-23')

    def test_a_suspensao_vale_para_o_prazo_de_recurso_tambem(self):
        cal = lai.montar_calendario(FEDERAL, FERIADOS, suspensoes=[{'inicio': '2026-03-23', 'fim': '2026-03-25', 'fonte': self.FONTE}])
        eventos = [{'tipo': 'protocolo', 'data': '2026-03-02', 'hora': '10:00'},
                   {'tipo': 'resposta', 'resposta': 'negada', 'ciencia_em': '2026-03-20'}]
        primeira = lai.avaliar(FEDERAL, cal, eventos, '2026-03-21')['cadeias'][0]['etapas'][1]
        self.assertEqual(primeira['fecha'], '2026-04-02')  # 21 a 30/03 sem os três suspensos: 10 dias até 02/04 (quinta)

    def test_suspensao_sem_fim_deixa_os_prazos_sem_data_e_avisa(self):
        cal = self.cal()
        r = lai.avaliar(FEDERAL, cal, [{'tipo': 'protocolo', 'data': '2026-03-02', 'hora': '10:00'}], '2026-03-20')
        self.assertEqual([c['estado'] for c in r['cadeias']], ['suspenso'])
        self.assertEqual(r['cadeias'][0]['etapas'], [])
        aviso = r['avisos'][0]
        self.assertEqual((aviso['codigo'], aviso['data']), ('prazos_suspensos', '2026-03-05'))
        self.assertIn('sem data de fim registrada', aviso['texto'])
        self.assertIn('Medida Provisória de exemplo', aviso['texto'])
        with self.assertRaisesRegex(lai.ErroLai, 'sem data de fim'):
            lai.fim_do_prazo(FEDERAL, cal, '2026-03-02', 20)

    def test_suspensao_invalida_e_recusada(self):
        for ruim in ({'inicio': '2026-03-05', 'fim': '2026-03-01'}, {'inicio': 'x'}, {'fim': '2026-03-01'}, 'x'):
            with self.subTest(ruim=ruim), self.assertRaises(lai.ErroLai):
                lai.montar_calendario(FEDERAL, FERIADOS, suspensoes=[ruim])


class PedidoReencaminhadoTest(unittest.TestCase):
    def avaliar(self, protocolo):
        cal = lai.montar_calendario(FEDERAL, FERIADOS)
        return lai.avaliar(FEDERAL, cal, [{'tipo': 'protocolo', 'reencaminhado': True, **protocolo}], '2026-03-16')['cadeias'][0]

    def test_o_pedido_reencaminhado_nasce_com_o_d0_do_recebimento_sem_exigir_a_hora(self):
        cadeia = self.avaliar({'data': '2026-03-13'})
        self.assertEqual((cadeia['d0'], cadeia['etapas'][0]['vencimento_inicial']['data']), ('2026-03-13', '2026-04-02'))
        sabado = self.avaliar({'data': '2026-03-14'})
        self.assertEqual(sabado['d0'], '2026-03-16', 'em dia sem expediente conta do próximo dia útil')

    def test_com_a_hora_o_corte_vale_tambem_no_reencaminhado(self):
        self.assertEqual(self.avaliar({'data': '2026-03-13', 'hora': '19:30'})['d0'], '2026-03-16')

    def test_o_pedido_comum_sem_hora_continua_pendente(self):
        cal = lai.montar_calendario(FEDERAL, FERIADOS)
        pendente = lai.avaliar(FEDERAL, cal, [{'tipo': 'protocolo', 'data': '2026-03-13'}], '2026-03-16')['cadeias'][0]
        self.assertEqual((pendente['estado'], pendente['falta']), ('pendente', ['hora_do_protocolo']))


if __name__ == '__main__':
    unittest.main()
