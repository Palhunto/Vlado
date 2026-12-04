"""Fase 10 (PROD-02, P47): a nova versão do texto e a reabertura com confirmação.

``redacao-nova-versao-previa`` (leitura) diz, sem gravar, o que acontece com cada afirmação; ``redacao-nova-versao`` só passa, quando apaga a revisão
humana de alguma afirmação (a reabre ou a remove), com ``confirmar_reabertura`` igual ao número de revisões afetadas (código ``reabertura_pendente``).
Sem modelo e sem rede.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import conferencia_redacao as redacao
import erros
import rotas_redacao
from test_dossie import Base, CONTA

EDITORA = {'id': 'conta-eda', 'nome': 'Eda Editora'}
TEXTO_V2 = 'A fonte declara valor 12 milhões. O valor foi pago em 2021.'  # a 1 reescrita, a 2 igual, a 3 removida


class Fixo(Base):
    def setUp(self):
        super().setUp()
        self.record = redacao.revisar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                           afirmacao_id=self.record['estado']['afirmacoes'][0]['id'], decisao='conferida_no_original'), EDITORA)

    def previa(self, texto):
        return rotas_redacao.executar(self.root, 'redacao-nova-versao-previa', {'caso': 'alpha', 'id': self.record['id'], 'texto': texto}, CONTA)

    def nova(self, texto, **extra):
        return redacao.nova_versao(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'], texto=texto, **extra), CONTA)

    def token(self, texto, **extra):
        corpo = {'caso': 'alpha', 'id': self.record['id'], 'texto': texto, **extra}
        return rotas_redacao.executar(self.root, 'redacao-nova-versao-previa', corpo, CONTA)['confirmar_reabertura']

    def historico(self):
        return len(redacao.detalhe(self.root, 'alpha', self.record['id'])['historico'])


class PreviaTest(Fixo):
    def test_texto_igual_nao_muda_nada(self):
        p = self.previa(self.record['estado']['texto'])
        self.assertEqual((p['texto_mudou'], p['revisoes_afetadas'], p['precisa_confirmar'], p['reabertas'], p['removidas'], p['novas']),
                         (False, 0, False, [], [], []))
        self.assertEqual(len(p['ficam']), 3)
        self.assertEqual(p['versao_nova'], p['versao_atual'])

    def test_a_previa_separa_ficam_reabertas_novas_e_removidas_e_diz_quem_perde_a_revisao(self):
        p = self.previa(TEXTO_V2 + ' Surgiu um fato novo no caso.')
        self.assertEqual((p['versao_atual'], p['versao_nova'], p['texto_mudou']), (1, 2, True))
        self.assertEqual([x['identificador'] for x in p['ficam']], ['AF-alpha-02'])
        (reaberta,) = p['reabertas']
        self.assertEqual((reaberta['identificador'], reaberta['frase_anterior'], reaberta['frase_nova']),
                         ('AF-alpha-01', 'A fonte declara valor 12.', 'A fonte declara valor 12 milhões.'))
        self.assertEqual((reaberta['perde_a_revisao']['decisao'], reaberta['perde_a_revisao']['por']), ('conferida_no_original', 'Eda Editora'))
        self.assertTrue(reaberta['perde_a_revisao']['em_utc'])
        self.assertEqual((reaberta['vinculos_que_seguem'], reaberta['pedido_de_ajuste_aberto']), (1, False))
        self.assertEqual([x['frase'] for x in p['novas']], ['Surgiu um fato novo no caso.'])
        (removida,) = p['removidas']
        self.assertEqual((removida['identificador'], removida['frase'], removida['perde_a_revisao']), ('AF-alpha-03', 'A obra parou em março.', None))
        self.assertEqual((p['revisoes_afetadas'], p['precisa_confirmar']), (1, True))
        self.assertRegex(p['confirmar_reabertura'], '^[a-f0-9]{64}$')

    def test_a_frase_removida_diz_que_perde_os_vinculos_e_a_reaberta_os_mantem(self):
        """Coruja (N1 de ccd4ca7): sair do texto leva os vínculos da frase; reabrir não."""
        p = self.previa('A fonte declara valor 12. A obra parou em março.')  # a 2ª (com a evidência E002) sai
        removida = next(x for x in p['removidas'] if x['identificador'] == 'AF-alpha-02')
        self.assertEqual(removida['perde_os_vinculos'], 1)
        r = self.previa('A fonte declara valor 12 milhões. O valor foi pago em 2021. A obra parou em março.')
        self.assertEqual([x['vinculos_que_seguem'] for x in r['reabertas']], [1])
        self.assertTrue(all(x['perde_os_vinculos'] == 0 for x in self.previa('A fonte declara valor 12.')['removidas'] if x['identificador'] == 'AF-alpha-03'))

    def test_a_frase_removida_com_pedido_de_ajuste_aberto_aparece_com_a_revisao_que_se_perde(self):
        self.record = redacao.revisar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                           afirmacao_id=self.record['estado']['afirmacoes'][2]['id'], decisao='precisa_de_ajuste',
                                                           observacao_revisao='Falta a fonte.'), EDITORA)
        p = self.previa('A fonte declara valor 12. O valor foi pago em 2021.')
        self.assertEqual([x['identificador'] for x in p['ficam']], ['AF-alpha-01', 'AF-alpha-02'])
        (removida,) = p['removidas']
        self.assertEqual((removida['pedido_de_ajuste_aberto'], removida['perde_a_revisao']['decisao'], removida['perde_a_revisao']['observacao']),
                         (True, 'precisa_de_ajuste', 'Falta a fonte.'))
        self.assertEqual(p['revisoes_afetadas'], 1)

    def test_a_rota_aceita_o_titulo_na_previa_e_ele_entra_no_token(self):
        corpo = {'caso': 'alpha', 'id': self.record['id'], 'texto': TEXTO_V2}
        sem = rotas_redacao.executar(self.root, 'redacao-nova-versao-previa', corpo, CONTA)
        com = rotas_redacao.executar(self.root, 'redacao-nova-versao-previa', {**corpo, 'titulo': 'Título novo'}, CONTA)
        self.assertNotEqual(sem['confirmar_reabertura'], com['confirmar_reabertura'])
        with self.assertRaisesRegex(ValueError, 'Título do texto'):
            rotas_redacao.executar(self.root, 'redacao-nova-versao-previa', {**corpo, 'titulo': ''}, CONTA)

    def test_a_previa_so_le_e_a_rota_aceita_so_os_campos_da_lista_e_o_texto_valido(self):
        antes = self.historico()
        self.previa(TEXTO_V2)
        self.assertEqual(self.historico(), antes)
        for corpo, trecho in (({'extra': 1}, 'Campos inválidos'), ({'texto': 5}, 'Texto da reportagem')):
            with self.subTest(corpo=corpo), self.assertRaisesRegex(ValueError, trecho):
                rotas_redacao.executar(self.root, 'redacao-nova-versao-previa', {'caso': 'alpha', 'id': self.record['id'], 'texto': TEXTO_V2, **corpo}
                                       if 'extra' in corpo else {'caso': 'alpha', 'id': self.record['id'], **corpo}, CONTA)


class ConfirmacaoTest(Fixo):
    def test_sem_confirmar_a_reabertura_e_recusada_com_codigo_proprio_e_nada_e_gravado(self):
        antes = self.historico()
        with self.assertRaisesRegex(ValueError, 'Reabertura pendente') as capturado:
            self.nova(TEXTO_V2)
        token = self.token(TEXTO_V2)
        self.assertEqual(erros.codigo_de(str(capturado.exception)), ('reabertura_pendente', {'afetadas': 1, 'token': token}))
        self.assertIn(f'confirmar_reabertura = {token}', str(capturado.exception))
        self.assertEqual(self.historico(), antes)

    def test_a_confirmacao_tem_de_ser_exatamente_o_token_da_previa(self):
        antes = self.historico()
        for ruim in ('0' * 64, 'a' * 64, 'f' * 64):
            with self.subTest(token=ruim), self.assertRaisesRegex(ValueError, 'Reabertura pendente'):
                self.nova(TEXTO_V2, confirmar_reabertura=ruim)
        for invalido in (1, 0, True, -1, 1.0, None, '1', 'abc', 'A' * 64, 'a' * 63):
            with self.subTest(invalido=invalido), self.assertRaisesRegex(ValueError, 'Confirmação da reabertura inválida') as capturado:
                self.nova(TEXTO_V2, confirmar_reabertura=invalido)
            self.assertEqual(erros.codigo_de(str(capturado.exception)), ('confirmacao_invalida', {}), 'um código estável para a tela traduzir')
        self.assertEqual(self.historico(), antes)
        self.assertEqual(self.previa(TEXTO_V2)['revisoes_afetadas'], 1, 'o número continua na resposta, para a tela mostrar')

    def test_a_cena_da_coruja_previa_edicao_do_texto_envio_com_o_token_antigo_e_recusado_com_o_token_novo(self):
        """Coruja (N3 da tela da nova versão): a prévia velha confirmava um conjunto diferente do que ela mostrou."""
        previa = self.previa(TEXTO_V2)
        antigo = previa['confirmar_reabertura']
        self.assertRegex(antigo, '^[a-f0-9]{64}$')
        editado = TEXTO_V2.replace('valor 12 milhões', 'valor 15 milhões')  # a pessoa mexe no texto depois de ver a prévia
        antes = self.historico()
        with self.assertRaisesRegex(ValueError, 'Reabertura pendente') as capturado:
            self.nova(editado, confirmar_reabertura=antigo)
        novo = erros.codigo_de(str(capturado.exception))[1]['token']
        self.assertNotEqual(novo, antigo, 'qualquer mudança no texto muda o token')
        self.assertEqual(novo, self.token(editado))
        self.assertEqual(self.historico(), antes, 'nada foi gravado')
        gravada = self.nova(editado, confirmar_reabertura=novo)
        self.assertEqual(redacao.detalhe(self.root, 'alpha', gravada['id'])['estado']['texto'], editado)

    def test_o_titulo_e_o_conjunto_de_revisoes_tambem_entram_no_token(self):
        base = self.token(TEXTO_V2)
        self.assertNotEqual(self.token(TEXTO_V2, titulo='Outro título'), base, 'o título enviado entra no token')
        self.assertEqual(self.token(TEXTO_V2, titulo=self.record['estado']['titulo']), base, 'o título atual é o padrão')
        with self.assertRaisesRegex(ValueError, 'Reabertura pendente'):
            self.nova(TEXTO_V2, titulo='Outro título', confirmar_reabertura=base)
        # a revisão que se apaga mudou depois da prévia: outro conjunto, outro token
        self.record = redacao.revisar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                           afirmacao_id=self.record['estado']['afirmacoes'][2]['id'], decisao='precisa_de_ajuste',
                                                           observacao_revisao='Falta a fonte.'), EDITORA)
        novo = self.token(TEXTO_V2)
        self.assertNotEqual(novo, base)
        self.assertEqual(self.previa(TEXTO_V2)['revisoes_afetadas'], 2)
        with self.assertRaisesRegex(ValueError, 'Reabertura pendente'):
            self.nova(TEXTO_V2, confirmar_reabertura=base)
        self.nova(TEXTO_V2, confirmar_reabertura=novo)

    def test_sem_revisao_afetada_nao_ha_token_nem_confirmacao(self):
        p = self.previa('A fonte declara valor 12. O valor foi pago em 2021. A obra parou em abril de 2022.')
        self.assertEqual((p['precisa_confirmar'], p['confirmar_reabertura'], p['revisoes_afetadas']), (False, None, 0))

    def test_confirmando_a_nova_versao_grava_reabre_a_afirmacao_e_apaga_so_a_revisao_dela(self):
        nova = self.nova(TEXTO_V2, confirmar_reabertura=self.token(TEXTO_V2))
        visao = redacao.conferencia(self.root, 'alpha', nova['id'])
        self.assertEqual(visao['versao'], 2)
        primeira = next(a for a in visao['afirmacoes'] if a['identificador'] == 'AF-alpha-01')
        self.assertEqual((primeira['reaberta'], primeira['revisao_humana'], len(primeira['evidencias'])), (True, None, 1))
        self.assertEqual(len(visao['afirmacoes']), 2)

    def test_quando_nenhuma_revisao_se_perde_nao_pede_confirmacao_e_o_titulo_sozinho_tambem_nao(self):
        livre = self.nova('A fonte declara valor 12. O valor foi pago em 2021. A obra parou em abril de 2022.')
        self.assertEqual(redacao.detalhe(self.root, 'alpha', livre['id'])['estado']['versao'], 2)
        self.record = livre
        trocado = self.nova(livre['estado']['texto'], titulo='Outro título')  # mesmo texto: só o título
        self.assertEqual(redacao.detalhe(self.root, 'alpha', trocado['id'])['estado']['titulo'], 'Outro título')

    def test_a_confirmacao_nao_e_gravada_no_registro_nem_vale_para_outro_pedido(self):
        nova = self.nova(TEXTO_V2, confirmar_reabertura=self.token(TEXTO_V2))
        for evento in redacao.detalhe(self.root, 'alpha', nova['id'])['historico']:
            self.assertNotIn('confirmar_reabertura', evento['estado'])
        self.record = nova
        with self.assertRaisesRegex(ValueError, 'Nada mudou no texto'):
            self.nova(TEXTO_V2, confirmar_reabertura='a' * 64)


def reconciliar_completo(identificador, versao, texto, anteriores):
    """A regra original (cada frase sem par compara com todas as antigas livres, uma a uma): a referência do teste."""
    import difflib
    from copy import deepcopy
    segments = redacao.dividir(texto)
    used, result = set(), [None] * len(segments)
    for i, segment in enumerate(segments):
        digest = redacao._digest(segment['texto'])
        same = next((a for a in anteriores if a['texto_sha256'] == digest and a['id'] not in used), None)
        if same:
            used.add(same['id'])
            result[i] = {**deepcopy(same), 'texto': segment['texto'], 'inicio': segment['inicio'], 'fim': segment['fim'], 'tipo': segment['tipo']}
    for i, segment in enumerate(segments):
        if result[i] is not None:
            continue
        best, score = None, redacao.SEMELHANCA_REABERTURA
        for old in anteriores:
            if old['id'] in used:
                continue
            ratio = difflib.SequenceMatcher(None, redacao._normal(old['texto']), redacao._normal(segment['texto'])).ratio()
            if ratio >= score:
                best, score = old, ratio
        if best:
            used.add(best['id'])
            result[i] = redacao._nova(identificador, versao, i, segment, evidencias=deepcopy(best['evidencias']), reaberta=True, anterior_id=best['id'])
        else:
            result[i] = redacao._nova(identificador, versao, i, segment)
    return result


PALAVRAS = ('obra contrato prefeitura valor milhões empresa licitação pagamento município órgão relatório auditoria aditivo processo cidade secretaria '
            'decreto emenda repasse convênio fiscal ministério parou atraso entrega terreno escola hospital ponte').split()


def texto_com_edicoes(sorteio, tamanho):
    """Um texto e a versão seguinte, editada no lugar: frases alteradas, reescritas, removidas e inseridas (nenhuma muda de lugar)."""
    def frase():
        return ' '.join(sorteio.choice(PALAVRAS) for _ in range(sorteio.randint(8, 16))).capitalize() + f' em {sorteio.randint(2010, 2024)}.'
    antigas = []
    while sum(len(f) + 1 for f in antigas) < tamanho:
        antigas.append(frase())
    novas = []
    for f in antigas:
        r = sorteio.random()
        if r < 0.15:
            novas.append(f.replace(' em 20', ' em 19', 1))
        elif r < 0.2:
            continue
        elif r < 0.3:
            novas += [frase(), f]
        elif r < 0.35:
            novas.append(frase())
        else:
            novas.append(f)
    return ' '.join(antigas), ' '.join(novas)


class DesempenhoTest(unittest.TestCase):
    def reconciliacao(self, texto_antigo, texto_novo):
        claims = [redacao._nova('Ctexto', 1, i, s) for i, s in enumerate(redacao.dividir(texto_antigo))]
        resumo = lambda rs: [(x['texto'], x.get('anterior_id'), x['reaberta'], x['id'] == next((c['id'] for c in claims if c['texto'] == x['texto']), None)) for x in rs]
        return claims, resumo

    def test_o_resultado_podado_e_o_do_calculo_completo_nos_textos_com_edicao_no_lugar(self):
        import random
        for semente, tamanho in ((1, 2500), (2, 6000), (3, 14000), (4, 14000)):  # o teto de pares separa o cálculo completo do podado: 14 mil já o passa
            with self.subTest(semente=semente, tamanho=tamanho):
                antigo, novo = texto_com_edicoes(random.Random(semente), tamanho)
                claims, resumo = self.reconciliacao(antigo, novo)
                podado = redacao._reconciliar('Ctexto', 2, novo, claims)
                completo = reconciliar_completo('Ctexto', 2, novo, claims)
                self.assertEqual([(x['texto'], x.get('anterior_id'), x['reaberta'], x['id']) for x in podado],
                                 [(x['texto'], x.get('anterior_id'), x['reaberta'], x['id']) for x in completo])
                self.assertGreater(sum(1 for x in podado if x['reaberta']), 3, 'a massa de teste tem frases alteradas')
        self.assertGreater(len(claims) * len(claims), redacao.TETO_DE_PARES, 'o maior texto passa do teto: usa o cálculo podado')

    def test_o_resultado_podado_tambem_e_igual_num_texto_real_com_um_bloco_inserido_antes(self):
        import random
        sorteio = random.Random(9)
        antigo, _ = texto_com_edicoes(sorteio, 14000)
        bloco = ' '.join(f'Parágrafo inserido número {n} sobre o caso da obra parada no município.' for n in range(30))
        corpo = antigo.replace(' em 2015.', ' em 2016.', 3)  # alterações depois do bloco
        novo = bloco + ' ' + corpo
        claims = [redacao._nova('Ctexto', 1, i, s) for i, s in enumerate(redacao.dividir(antigo))]
        podado = redacao._reconciliar('Ctexto', 2, novo, claims)
        completo = reconciliar_completo('Ctexto', 2, novo, claims)
        self.assertEqual([(x.get('anterior_id'), x['reaberta'], x['id']) for x in podado], [(x.get('anterior_id'), x['reaberta'], x['id']) for x in completo],
                         'as âncoras seguem as frases idênticas: o bloco inserido não desloca as alteradas para fora da janela')

    def test_cinquenta_mil_caracteres_em_menos_de_dois_segundos_mesmo_com_setenta_por_cento_reescritas(self):
        import random
        import time
        sorteio = random.Random(5)
        antigo, _ = texto_com_edicoes(sorteio, 50000)
        frases = [f for f in antigo.split('. ') if f]
        novo = '. '.join(' '.join(sorteio.choice(PALAVRAS) for _ in range(12)).capitalize() + f' em {sorteio.randint(2010, 2024)}' if sorteio.random() < 0.7 else f
                         for f in frases) + '.'
        claims = [redacao._nova('Ctexto', 1, i, s) for i, s in enumerate(redacao.dividir(antigo))]
        t0 = time.time()
        redacao._reconciliar('Ctexto', 2, novo, claims)
        self.assertLess(time.time() - t0, 4.0, 'meta: 2 s; o dobro de folga para a máquina lenta')


class FraseLongaTest(unittest.TestCase):
    def test_uma_frase_de_50_mil_caracteres_sem_ponto_reconcilia_em_menos_de_dois_segundos(self):
        """Coruja (B1 de ccd4ca7): o SequenceMatcher sem autojunk levava 39 s numa frase longa sem ponto (50 mil caracteres)."""
        import random
        import time
        sorteio = random.Random(3)
        palavras = ' '.join(sorteio.choice(PALAVRAS) for _ in range(7000))[:50000]
        antigo = palavras + '.'
        novo = palavras[:25000] + ' acrescentada no meio' + palavras[25000:] + '.'
        claims = [redacao._nova('Ctexto', 1, i, s) for i, s in enumerate(redacao.dividir(antigo))]
        self.assertEqual(len(claims), 1, 'uma frase só, sem ponto no meio')
        t0 = time.time()
        resultado = redacao._reconciliar('Ctexto', 2, novo, claims)
        self.assertLess(time.time() - t0, 2.0)
        self.assertEqual((len(resultado), resultado[0]['reaberta'], resultado[0]['anterior_id']), (1, True, claims[0]['id']), 'continua achando a antiga')

    def test_a_previa_com_frase_longa_tambem_e_rapida(self):
        import random
        import time
        sorteio = random.Random(4)
        antigo = ' '.join(sorteio.choice(PALAVRAS) for _ in range(5000))[:30000] + '.'
        claims = [redacao._nova('Ctexto', 1, i, s) for i, s in enumerate(redacao.dividir(antigo))]
        t0 = time.time()
        redacao._reconciliar('Ctexto', 2, antigo.replace('obra', 'ponte', 3), claims)
        self.assertLess(time.time() - t0, 2.0)


class AlfabetoGrandeTest(unittest.TestCase):
    """Coruja: um texto aleatório de 50 mil caracteres levava cerca de 20 s. Com um alfabeto grande, nenhum caractere passa de 1%, o autojunk do
    difflib não descarta nada e cada par de frases longas custava o quadrado do tamanho. Na semelhança, a frase conta no máximo por
    TETO_DA_FRASE_NA_SEMELHANCA caracteres (o começo e o fim)."""

    def texto(self, sorteio, letras, tamanho=50000, frase=400):
        partes = []
        while sum(map(len, partes)) < tamanho:
            partes.append(''.join(sorteio.choice(letras) for _ in range(frase)) + '. ')
        return ''.join(partes)[:tamanho]

    def test_nenhuma_comparacao_passa_do_teto_e_o_texto_de_alfabeto_grande_e_rapido(self):
        import difflib
        import random
        import time
        from unittest.mock import patch
        sorteio = random.Random(11)
        letras = [chr(c) for c in range(0x100, 0x100 + 400) if chr(c).isalpha()]
        antigo, novo = self.texto(sorteio, letras), self.texto(sorteio, letras)
        claims = [redacao._nova('Ctexto', 1, i, s) for i, s in enumerate(redacao.dividir(antigo))]
        self.assertTrue(any(len(c['texto']) > redacao.TETO_DA_FRASE_NA_SEMELHANCA for c in claims), 'a massa tem frases acima do teto')
        maiores = []

        class Espiao(difflib.SequenceMatcher):
            def set_seq1(self, a):
                maiores.append(len(a))
                super().set_seq1(a)

            def set_seq2(self, b):
                maiores.append(len(b))
                super().set_seq2(b)
        with patch.object(redacao.difflib, 'SequenceMatcher', Espiao):
            t0 = time.time()
            redacao._reconciliar('Ctexto', 2, novo, claims)
            tempo = time.time() - t0
        self.assertTrue(maiores)
        self.assertLessEqual(max(maiores), redacao.TETO_DA_FRASE_NA_SEMELHANCA)
        self.assertLess(tempo, 4.0, 'meta: 2 s; o dobro de folga para a máquina lenta')

    def test_abaixo_do_teto_a_frase_e_comparada_inteira(self):
        frase = 'Contrato de obra ' * 58  # 986 caracteres
        self.assertLessEqual(len(redacao._normal(frase)), redacao.TETO_DA_FRASE_NA_SEMELHANCA)
        self.assertEqual(redacao._para_semelhanca(frase), redacao._normal(frase))
        longa = 'a' * 600 + 'b' * 600
        self.assertEqual(redacao._para_semelhanca(longa), 'a' * 500 + 'b' * 500)


class UmaContaSoTest(Fixo):
    def test_a_previa_e_a_gravacao_reconciliam_uma_vez_so(self):
        from unittest.mock import patch
        with patch.object(redacao, '_reconciliar', wraps=redacao._reconciliar) as conta:
            self.previa(TEXTO_V2)
            self.nova(TEXTO_V2, confirmar_reabertura=self.token(TEXTO_V2))
        self.assertEqual(conta.call_count, 1, 'a gravação reaproveita a conta da prévia')

    def test_o_que_mudou_entre_a_previa_e_a_gravacao_refaz_a_conta(self):
        """A chave leva as afirmações inteiras: uma revisão nova (ou vínculo novo) depois da prévia não é servida do que estava guardado."""
        from unittest.mock import patch
        self.previa(TEXTO_V2)
        self.record = redacao.revisar(self.root, self.base(id=self.record['id'], anterior_sha256=self.record['sha256'],
                                                           afirmacao_id=self.record['estado']['afirmacoes'][1]['id'], decisao='precisa_de_ajuste',
                                                           observacao_revisao='Falta a fonte.'), EDITORA)
        with patch.object(redacao, '_reconciliar', wraps=redacao._reconciliar) as conta:
            self.nova(TEXTO_V2, confirmar_reabertura=self.token(TEXTO_V2))
        self.assertEqual(conta.call_count, 1, 'o estado mudou: conta de novo')
        visao = redacao.conferencia(self.root, 'alpha', self.record['id'])
        segunda = next(a for a in visao['afirmacoes'] if a['identificador'] == 'AF-alpha-02')
        self.assertEqual(segunda['revisao_humana']['decisao'], 'precisa_de_ajuste', 'a revisão nova está na versão gravada (frase igual: mantém)')


if __name__ == '__main__':
    unittest.main()
