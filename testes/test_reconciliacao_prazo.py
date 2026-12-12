"""O prazo da reconciliação da nova versão (R2 da Coruja no primeiro uso, 04/12/2026).

Um texto montado para custar caro dentro do limite de 50 mil caracteres (49 frases de 1.000 caracteres, as mesmas letras em outra ordem) levava
17 s nas comparações, na prévia (e sob a trava da gravação, quando a conta da prévia não serve mais). Agora as comparações têm prazo, de 5 s de
processador: passado ele, a frase em comparação e as que faltam entram como novas, o lado seguro, e a prévia diz que houve corte. As idênticas se
acham por índice do hash, e as candidatas por busca binária. Nos textos normais o resultado é exatamente o de antes: a referência é a reconciliação
de antes desta mudança, copiada aqui. Textos sintéticos; sem modelo e sem rede.
"""
import bisect
from collections import Counter
from contextlib import redirect_stderr
from copy import deepcopy
import difflib
import io
from pathlib import Path
import random
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import conferencia_redacao as redacao  # noqa: E402
import erros  # noqa: E402
import test_reabertura  # noqa: E402
from test_reabertura import PALAVRAS, texto_com_edicoes  # noqa: E402


def _candidatas_de_antes(i, ancoras_novas, ancoras_antigas, antigas, posicao_das_antigas, total_novo, todos_os_pares):
    if todos_os_pares:
        return antigas
    k = bisect.bisect_left(ancoras_novas, i)
    inicio_antigo = ancoras_antigas[k - 1] + 1 if k > 0 else 0
    fim_antigo = ancoras_antigas[k] if k < len(ancoras_antigas) else max(posicao_das_antigas.values(), default=-1) + 1
    inicio_novo = ancoras_novas[k - 1] + 1 if k > 0 else 0
    fim_novo = ancoras_novas[k] if k < len(ancoras_novas) else total_novo
    entre = [a for a in antigas if inicio_antigo <= posicao_das_antigas[a['id']] < fim_antigo]
    if len(entre) <= 2 * redacao.JANELA_DA_RECONCILIACAO + 1:
        return entre
    proporcao = (i - inicio_novo) / max(1, fim_novo - inicio_novo)
    esperada = inicio_antigo + round(proporcao * max(0, fim_antigo - inicio_antigo - 1))
    return [a for a in entre if abs(posicao_das_antigas[a['id']] - esperada) <= redacao.JANELA_DA_RECONCILIACAO]


def reconciliar_de_antes(identificador, versao, texto, anteriores, comparacoes=None):
    """A reconciliação de antes do prazo (integracao-crunch 365324e), copiada como referência: as idênticas achadas de uma em uma, as candidatas pela
    varredura das antigas. ``comparacoes``: quantas comparações caras (``ratio``) cabem antes do prazo; ``None``, sem prazo, como era. Devolve o
    resultado, quantas afirmações alteradas entraram como novas pelo corte e quantas comparações caras foram feitas."""
    segments = redacao.dividir(texto)
    used, result = set(), [None] * len(segments)
    for i, segment in enumerate(segments):
        digest = redacao._digest(segment['texto'])
        same = next((a for a in anteriores if a['texto_sha256'] == digest and a['id'] not in used), None)
        if same:
            used.add(same['id'])
            result[i] = {**deepcopy(same), 'texto': segment['texto'], 'inicio': segment['inicio'], 'fim': segment['fim'], 'tipo': segment['tipo']}
    pendentes = [i for i, r in enumerate(result) if r is None]
    livres = [a for a in anteriores if a['id'] not in used]
    posicao = {a['id']: n for n, a in enumerate(anteriores)}
    ancoras = sorted((i, posicao[r['id']]) for i, r in enumerate(result) if r is not None)
    ancoras_novas, ancoras_antigas = [x[0] for x in ancoras], [x[1] for x in ancoras]
    normais = {a['id']: redacao._para_semelhanca(a['texto']) for a in livres}
    letras = {k: Counter(v) for k, v in normais.items()}
    todos = len(pendentes) * len(livres) <= redacao.TETO_DE_PARES
    comparador = difflib.SequenceMatcher(None)
    feitas, cortada = 0, None
    for i in pendentes:
        segment = segments[i]
        base = redacao._para_semelhanca(segment['texto'])
        comparador.set_seq2(base)
        letras_base = Counter(base)
        best, score = None, redacao.SEMELHANCA_REABERTURA
        for old in _candidatas_de_antes(i, ancoras_novas, ancoras_antigas, livres, posicao, len(segments), todos):
            if old['id'] in used:
                continue
            velho = normais[old['id']]
            soma = len(velho) + len(base)
            if not soma or 2 * min(len(velho), len(base)) < score * soma:
                continue
            menor, maior = (letras_base, letras[old['id']]) if len(letras_base) <= len(letras[old['id']]) else (letras[old['id']], letras_base)
            if 2 * sum(min(v, maior.get(k, 0)) for k, v in menor.items()) < score * soma:
                continue
            if comparacoes is not None and feitas >= comparacoes:
                cortada = i
                break
            feitas += 1
            comparador.set_seq1(velho)
            ratio = comparador.ratio()
            if ratio >= score:
                best, score = old, ratio
        if cortada is not None:
            break
        if best:
            used.add(best['id'])
            result[i] = redacao._nova(identificador, versao, i, segment, evidencias=deepcopy(best['evidencias']), reaberta=True,
                                      anterior_id=best['id'])
        else:
            result[i] = redacao._nova(identificador, versao, i, segment)
    restantes = pendentes[pendentes.index(cortada):] if cortada is not None else []
    for i in restantes:
        result[i] = redacao._nova(identificador, versao, i, segments[i])
    return result, len(restantes), feitas


def afirmacoes(texto):
    """As afirmações da versão 1, cada uma com um vínculo e uma revisão sintéticos: a comparação mostra o que segue e o que se perde."""
    claims = [redacao._nova('Ctexto', 1, i, s) for i, s in enumerate(redacao.dividir(texto))]
    for n, claim in enumerate(claims):
        claim['evidencias'] = [{'evidencia_id': f'E{n:05d}', 'papel': 'suporte'}]
        claim['revisao_humana'] = {'decisao': 'conferida_no_original', 'sequencia': n}
    return claims


def reconciliar(texto, anteriores):
    """A reconciliação do módulo e o que ela escreveu no stderr (o aviso do prazo)."""
    erro = io.StringIO()
    with redirect_stderr(erro):
        resultado = redacao._reconciliar('Ctexto', 2, texto, anteriores)
    return resultado, erro.getvalue()


def frase(sorteio):
    return ' '.join(sorteio.choice(PALAVRAS) for _ in range(sorteio.randint(6, 14))).capitalize() + f' em {sorteio.randint(2010, 2024)}.'


def mexido(sorteio, frases):
    """Uma nova versão com tudo o que uma edição faz: frase alterada, reescrita, apagada, inserida, repetida e blocos trocados de lugar."""
    novas = []
    for f in frases:
        r = sorteio.random()
        if r < 0.2:
            novas.append(f.replace(' em 20', ' em 19', 1))
        elif r < 0.27:
            continue
        elif r < 0.34:
            novas += [frase(sorteio), f]
        elif r < 0.4:
            novas.append(frase(sorteio))
        elif r < 0.45:
            novas += [f, f]
        else:
            novas.append(f)
    if novas and sorteio.random() < 0.4:
        a, b = sorted(sorteio.sample(range(len(novas) + 1), 2))
        novas = novas[a:b] + novas[:a] + novas[b:]
    return novas


def cena_da_coruja(distintas=91, vezes=11, linhas=49):
    """A sonda dela (semelhanca_pior_caso.py): linhas de cerca de 1.000 caracteres com as mesmas letras em outra ordem, nenhuma acima de 1% + 1."""
    sorteio = random.Random(7)
    letras = [chr(c) for c in range(0x100, 0x100 + 600) if chr(c).isalpha()][:distintas]

    def texto():
        base = list(letras) * vezes
        partes = []
        for _ in range(linhas):
            sorteio.shuffle(base)
            corpo = ''.join(base)
            partes.append(f'{corpo[:300]} {corpo[300:600]} {corpo[600:]}')
        return '\n'.join(partes)
    return texto(), texto()


class Relogio:
    """Um relógio falso: parado em 0 nas primeiras ``leituras`` e, daí em diante, muito depois do prazo. A primeira leitura é a que marca o prazo; cada
    outra vem antes de uma comparação cara."""

    def __init__(self, leituras):
        self.restantes, self.lidas = leituras, 0

    def __call__(self):
        self.lidas += 1
        if self.restantes > 0:
            self.restantes -= 1
            return 0.0
        return 1e9


def limpar_contas():
    """As contas guardadas e as marcas de corte (o processo é um só para os testes): uma de outro teste, com a mesma chave, não vaza."""
    redacao._RECONCILIACOES.clear()
    redacao._CONTAS_CORTADAS.clear()


class EquivalenciaTest(unittest.TestCase):
    """Sem o corte, o resultado é exatamente o de antes, campo a campo (identidade, vínculos, revisão, reabertura e anterior), com as mesmas
    comparações caras: o índice das idênticas e a busca binária das candidatas não mudam nada. O prazo fica desligado aqui; que os textos normais não
    chegam a ele, o TempoTest mostra com o relógio de verdade."""

    def setUp(self):
        desligado = patch.object(redacao, 'PRAZO_DA_RECONCILIACAO', float('inf'))
        desligado.start()
        self.addCleanup(desligado.stop)

    def igual_ao_de_antes(self, antigo, novo):
        claims = afirmacoes(antigo)
        resultado, aviso = reconciliar(novo, claims)
        self.assertEqual(aviso, '')
        esperado, _, comparacoes = reconciliar_de_antes('Ctexto', 2, novo, claims)
        self.assertEqual(resultado, esperado)
        contador = Relogio(10 ** 9)
        with patch.object(redacao, '_relogio', contador):
            reconciliar(novo, claims)
        self.assertEqual(contador.lidas - 1, comparacoes, 'as mesmas comparações caras de antes, nem uma a mais')
        return claims, resultado

    def test_textos_com_edicao_no_lugar_de_dois_a_cinquenta_mil_caracteres(self):
        for semente, tamanho in ((1, 2500), (2, 6000), (3, 14000), (4, 30000), (5, 50000)):
            with self.subTest(semente=semente, tamanho=tamanho):
                antigo, novo = texto_com_edicoes(random.Random(semente), tamanho)
                claims, resultado = self.igual_ao_de_antes(antigo, novo)
                self.assertGreater(sum(1 for r in resultado if r['reaberta']), 3, 'a massa tem frases reabertas')
        self.assertGreater(len(claims) ** 2, redacao.TETO_DE_PARES, 'os maiores passam do teto de pares: valem a janela e as âncoras')

    def test_cinquenta_mil_caracteres_com_setenta_por_cento_reescritas(self):
        sorteio = random.Random(5)
        antigo, _ = texto_com_edicoes(sorteio, 50000)
        frases = [f for f in antigo.split('. ') if f]
        novo = '. '.join(' '.join(sorteio.choice(PALAVRAS) for _ in range(12)).capitalize() + f' em {sorteio.randint(2010, 2024)}'
                         if sorteio.random() < 0.7 else f for f in frases) + '.'
        self.igual_ao_de_antes(antigo, novo)

    def test_edicoes_sorteadas_com_repeticoes_e_blocos_trocados_de_lugar(self):
        """Frases repetidas (a primeira livre, na ordem das anteriores, é a idêntica) e blocos trocados (âncoras fora de ordem: trecho vazio)."""
        for semente in range(40):
            with self.subTest(semente=semente):
                sorteio = random.Random(100 + semente)
                frases = [frase(sorteio) for _ in range(sorteio.choice((8, 30, 70, 140)))]
                frases += sorteio.sample(frases, len(frases) // 5)  # repetidas no texto anterior
                self.igual_ao_de_antes(' '.join(frases), ' '.join(mexido(sorteio, frases)))

    def test_frases_curtas_todas_alteradas_sem_ancora(self):
        antigo = ' '.join(f'Ab{k:04d} cd ef.' for k in range(900))
        novo = ' '.join(f'Ab{k:04d} cd eg.' for k in range(900))
        _, resultado = self.igual_ao_de_antes(antigo, novo)
        self.assertTrue(all(r['reaberta'] for r in resultado))

    def test_frases_maiores_que_o_teto_da_semelhanca(self):
        sorteio = random.Random(8)
        longas = [' '.join(sorteio.choice(PALAVRAS) for _ in range(190)) + f' em {2000 + n}.' for n in range(12)]
        self.assertTrue(all(len(f) > redacao.TETO_DA_FRASE_NA_SEMELHANCA for f in longas))
        novas = [f.replace(' em 20', ' no ano 20', 1) if n % 3 == 0 else f for n, f in enumerate(longas)]
        self.igual_ao_de_antes(' '.join(longas), ' '.join(novas))

    def test_textos_vazios_e_sem_nada_em_comum(self):
        self.igual_ao_de_antes('', 'A obra parou em 2019.')
        self.igual_ao_de_antes('A obra parou em 2019.', '')
        self.igual_ao_de_antes('A obra parou em 2019. O contrato venceu ontem.', 'Nada disso vale aqui. Outro texto inteiro agora.')


class PrazoTest(unittest.TestCase):
    """Passado o prazo, a frase em comparação e as que faltam entram como novas; as que já se compararam ficam como estavam. O relógio é falso: o
    corte cai sempre no mesmo ponto."""

    def setUp(self):
        antigo, self.novo = texto_com_edicoes(random.Random(3), 6000)
        self.claims = afirmacoes(antigo)
        self.completo, aviso = reconciliar(self.novo, self.claims)
        self.assertEqual(aviso, '')
        _, _, self.comparacoes = reconciliar_de_antes('Ctexto', 2, self.novo, self.claims)
        self.pendentes = [i for i, r in enumerate(self.completo) if r['id'] not in {c['id'] for c in self.claims}]
        self.assertGreater(self.comparacoes, 20)

    def cortado(self, comparacoes_antes_do_prazo):
        with patch.object(redacao, '_relogio', Relogio(1 + comparacoes_antes_do_prazo)):
            return reconciliar(self.novo, self.claims)

    def nova(self, i, afirmacao):
        return afirmacao == redacao._nova('Ctexto', 2, i, redacao.dividir(self.novo)[i])

    def test_as_que_faltam_entram_como_novas_e_as_comparadas_ficam_como_estavam(self):
        for feitas in (0, 1, self.comparacoes // 3, self.comparacoes // 2, self.comparacoes - 1):
            with self.subTest(comparacoes_antes_do_prazo=feitas):
                esperado, restantes, _ = reconciliar_de_antes('Ctexto', 2, self.novo, self.claims, comparacoes=feitas)
                # o esperado é o lado seguro: as idênticas intactas, as comparadas como no cálculo inteiro, o resto novas
                corte = len(self.pendentes) - restantes
                self.assertGreater(restantes, 0)
                self.assertTrue(all(esperado[i] == self.completo[i] for i in range(len(esperado)) if i not in self.pendentes))
                self.assertTrue(all(esperado[i] == self.completo[i] for i in self.pendentes[:corte]))
                self.assertTrue(all(self.nova(i, esperado[i]) for i in self.pendentes[corte:]))
                resultado, aviso = self.cortado(feitas)
                self.assertEqual(resultado, esperado)
                self.assertIn(f'{restantes} de {len(self.pendentes)} afirmações', aviso)
                self.assertEqual(aviso.count('\n'), 1, 'um aviso só')
        tudo, _ = self.cortado(0)
        self.assertTrue(any(self.completo[i]['reaberta'] for i in self.pendentes), 'sem o prazo, havia frases reabertas')
        self.assertFalse(any(tudo[i]['reaberta'] or tudo[i]['evidencias'] for i in self.pendentes), 'cortado no começo: nenhuma herda vínculo')

    def test_o_aviso_nao_leva_o_texto(self):
        _, aviso = self.cortado(0)
        self.assertTrue(aviso.startswith('Conferência da redação: a reconciliação passou do prazo'))
        for afirmacao in redacao.dividir(self.novo):
            self.assertNotIn(afirmacao['texto'][:20], aviso)

    def test_a_frase_em_comparacao_nao_fica_com_o_melhor_achado_ate_ali(self):
        """A frase nova parece com as duas antigas: comparada a primeira, o prazo passa antes da segunda. Ela entra como nova, sem os vínculos da
        primeira: o melhor até ali pode não ser o melhor de todos."""
        antigo = 'O contrato da obra foi assinado em 2019 pela prefeitura. O contrato da obra foi assinado em 2012 pela prefeitura.'
        novo = 'O contrato da obra foi assinado em 2021 pela prefeitura.'
        claims = afirmacoes(antigo)
        completo, _ = reconciliar(novo, claims)
        self.assertTrue(completo[0]['reaberta'], 'sem o prazo, ela reabre uma das duas')
        with patch.object(redacao, '_relogio', Relogio(2)):  # o prazo e a primeira comparação
            resultado, aviso = reconciliar(novo, claims)
        self.assertEqual(resultado, [redacao._nova('Ctexto', 2, 0, redacao.dividir(novo)[0])])
        self.assertIn('1 de 1 afirmações', aviso)

    def test_a_previa_e_a_gravacao_usam_a_mesma_conta_cortada(self):
        """A gravação reaproveita a reconciliação da prévia (_reconciliar_uma_vez): o que a pessoa viu na prévia é o que se grava, mesmo cortado."""
        limpar_contas()
        with patch.object(redacao, '_relogio', Relogio(1)):
            erro = io.StringIO()
            with redirect_stderr(erro):
                previa = redacao._reconciliar_uma_vez('Ctexto', 2, self.novo, self.claims)
        gravacao = redacao._reconciliar_uma_vez('Ctexto', 2, self.novo, self.claims)  # relógio de verdade: viria inteira se refizesse a conta
        self.assertEqual(gravacao, previa)
        self.assertNotEqual(gravacao, self.completo)
        limpar_contas()


def reescrita_de_todas_as_frases(fracao):
    """Um texto de 50 mil caracteres e a versão seguinte com ``fracao`` das palavras trocadas em todas as frases, no lugar."""
    sorteio = random.Random(11)
    antigo, _ = texto_com_edicoes(random.Random(5), 50000)
    novas = []
    for frase in (s['texto'] for s in redacao.dividir(antigo)):
        corpo, ano = frase.rsplit(' em ', 1)
        palavras = corpo.split(' ')
        for k in sorteio.sample(range(len(palavras)), max(1, round(fracao * len(palavras)))):
            palavras[k] = sorteio.choice(PALAVRAS)
        novas.append(' '.join(palavras).capitalize() + ' em ' + ano)
    return antigo, ' '.join(novas)


class TempoTest(unittest.TestCase):
    """Os tempos, com o relógio de verdade do prazo (o processador da thread), medidos também em processador: a espera pela vez, com a máquina
    carregada pelos outros testes, não entra. A disputa do núcleo ainda pesa (até 2 vezes), e as folgas daqui a cobrem. A cena da Coruja roda com
    um prazo de 1 s: o mecanismo é o do prazo de 5 s, sem gastar 5 s na suíte."""

    def test_edicoes_normais_em_cinquenta_mil_caracteres_nao_chegam_ao_prazo(self):
        antigo, novo = texto_com_edicoes(random.Random(5), 50000)
        claims = afirmacoes(antigo)
        resultado, aviso = reconciliar(novo, claims)
        self.assertEqual(aviso, '', 'cerca de 0,1 s de processador: longe do prazo')
        self.assertEqual(resultado, reconciliar_de_antes('Ctexto', 2, novo, claims)[0])

    def test_a_cena_da_coruja_para_no_prazo(self):
        antigo, novo = cena_da_coruja()
        claims = afirmacoes(antigo)
        self.assertEqual(len(claims), 49)
        self.assertLessEqual(max(len(antigo), len(novo)), redacao.LIMITE_TEXTO, 'cabe no limite da Mesa')
        with patch.object(redacao, 'PRAZO_DA_RECONCILIACAO', 1.0):
            inicio = time.process_time()
            resultado, aviso = reconciliar(novo, claims)
            gasto = time.process_time() - inicio
        self.assertLess(gasto, 1.0 + 1.0, 'antes: 17 s na máquina parada da Coruja')
        self.assertIn('passou do prazo de 1 s', aviso)
        self.assertFalse(any(r['reaberta'] for r in resultado), 'nenhuma frase dela se parece com outra: todas novas, como antes')

    def test_a_reescrita_de_quarenta_por_cento_das_palavras_em_todas_as_frases_passa_inteira(self):
        """Reescrita legítima pesada: 1,1 a 1,6 s de processador, longe dos 5 s, mesmo com a máquina cheia (com 60%, 2,5 a 3,2 s; com 70%, 3,7 a 4,0 s,
        medidos à parte: com o prazo de 2 s, essas perdiam parte das reabertas)."""
        antigo, novo = reescrita_de_todas_as_frases(0.4)
        claims = afirmacoes(antigo)
        resultado, aviso = reconciliar(novo, claims)
        self.assertEqual(aviso, '', 'sem corte: o resultado é o da conta inteira, que o EquivalenciaTest compara com o de antes')
        self.assertGreater(sum(r['reaberta'] for r in resultado), 0.9 * len(resultado), 'quase todas reabrem')

    def test_milhares_de_frases_curtas_terminam_em_menos_de_dois_segundos(self):
        """Antes: 8 s com 3.500 frases curtas alteradas (a varredura das candidatas) e 2 s com 5 mil iguais (a busca das idênticas). Os 2 s são a meta
        do b76a08c, não o prazo: a guarda é do índice e da busca binária."""
        antigo = ' '.join(f'Ab{k:04d} cd ef.' for k in range(3500))
        novo = ' '.join(f'Ab{k:04d} cd eg.' for k in range(3500))
        claims = afirmacoes(antigo)
        inicio = time.process_time()
        resultado, aviso = reconciliar(novo, claims)
        self.assertLess(time.process_time() - inicio, 2.0)
        self.assertEqual(aviso, '')
        self.assertEqual([r['anterior_id'] for r in resultado], [c['id'] for c in claims], 'cada uma reabre a sua')
        iguais = ' '.join('Aa bb cc.' for _ in range(4999))
        claims = afirmacoes(iguais)
        inicio = time.process_time()
        resultado, aviso = reconciliar(iguais + ' Dd ee ff.', claims)
        self.assertLess(time.process_time() - inicio, 2.0)
        self.assertEqual(aviso, '')
        self.assertEqual([r['id'] for r in resultado[:-1]], [c['id'] for c in claims], 'as iguais ficam, na ordem')


class AvisoDoCorteTest(test_reabertura.Fixo):
    """A prévia diz se o prazo cortou a reconciliação (``reconciliacao_cortada``, verdadeiro ou falso, sem texto), para a tela avisar a pessoa
    (decisão do Maestro, 04/12). Pela rota de verdade, com o registro do test_reabertura: a frase 1 reescrita, a 2 igual, a 3 removida."""

    def setUp(self):
        super().setUp()
        limpar_contas()  # a conta guardada de outro teste, com a mesma chave, não serve aqui; e a cortada daqui não vaza
        self.addCleanup(limpar_contas)

    def test_sem_corte_o_campo_e_falso(self):
        p = self.previa(test_reabertura.TEXTO_V2)
        self.assertIs(p['reconciliacao_cortada'], False)
        self.assertEqual([x['identificador'] for x in p['reabertas']], ['AF-alpha-01'])

    def test_texto_igual_nao_reconcilia_e_o_campo_e_falso(self):
        self.assertIs(self.previa(self.record['estado']['texto'])['reconciliacao_cortada'], False)

    def test_com_corte_o_campo_e_verdadeiro_e_o_token_leva_o_corte(self):
        erro = io.StringIO()
        with patch.object(redacao, '_relogio', Relogio(1)), redirect_stderr(erro):
            cortada = self.previa(test_reabertura.TEXTO_V2)
        self.assertIs(cortada['reconciliacao_cortada'], True)
        self.assertEqual((cortada['reabertas'], [x['frase'] for x in cortada['novas']]), ([], ['A fonte declara valor 12 milhões.']))
        self.assertEqual(sorted(x['identificador'] for x in cortada['removidas']), ['AF-alpha-01', 'AF-alpha-03'], 'a antiga sai, com os vínculos')
        self.assertIn('passou do prazo', erro.getvalue())
        self.assertIs(self.previa(test_reabertura.TEXTO_V2)['reconciliacao_cortada'], True, 'a conta guardada guarda o corte junto')
        limpar_contas()
        inteira = self.previa(test_reabertura.TEXTO_V2)
        self.assertIs(inteira['reconciliacao_cortada'], False)
        # Reaberta ou removida, a revisão se perde igual, mas o token da prévia cortada leva o corte: a gravação que refaz a conta inteira não o
        # confirma (nota da Coruja sobre cf340c05). O da inteira é o de antes do corte entrar no token.
        self.assertNotEqual(inteira['confirmar_reabertura'], cortada['confirmar_reabertura'])
        r = redacao.detalhe(self.root, 'alpha', self.record['id'])
        self.assertEqual(inteira['confirmar_reabertura'], redacao.token_da_reabertura(
            self.record['id'], 1, [f'{r["estado"]["afirmacoes"][0]["id"]}#{r["estado"]["afirmacoes"][0]["revisao_humana"]["sequencia"]}'],
            test_reabertura.TEXTO_V2, r['estado']['titulo']))



class ContaRefeitaNaGravacaoTest(test_reabertura.Fixo):
    """B1 da Coruja sobre 105f4582: a conta sai da memória entre a prévia e a gravação (a Mesa reinicia, ou seis outras prévias a empurram), a
    gravação a refaz, e o prazo corta onde a prévia não cortou. Sem a guarda, a frase 1, que a prévia mostrou reaberta com 1 vínculo, era gravada
    como nova, sem vínculos, com o mesmo token (a revisão se perde igual) e sem falar em corte. Com a guarda, a gravação é recusada
    (``reconciliacao_refeita``) e nada é gravado; a prévia pedida de novo mostra o que vai ser gravado. O relógio falso é o da casa."""

    def setUp(self):
        super().setUp()
        limpar_contas()
        self.addCleanup(limpar_contas)

    def empurrar_da_memoria(self):
        for i in range(6):  # seis prévias de outros textos: a conta da primeira sai do cache
            self.previa(f'{test_reabertura.TEXTO_V2} Fato novo número {i}.')

    def vinculos_da_primeira(self):
        estado = redacao.detalhe(self.root, 'alpha', self.record['id'])['estado']
        return estado['versao'], len(estado['afirmacoes'][0]['evidencias'])

    def test_a_cena_da_coruja_a_gravacao_cortada_e_recusada_e_nada_e_gravado(self):
        previa = self.previa(test_reabertura.TEXTO_V2)
        self.assertIs(previa['reconciliacao_cortada'], False)
        self.assertEqual([(x['identificador'], x['vinculos_que_seguem']) for x in previa['reabertas']], [('AF-alpha-01', 1)])
        self.empurrar_da_memoria()
        antes, historico = self.vinculos_da_primeira(), self.historico()
        with patch.object(redacao, '_relogio', Relogio(1)), redirect_stderr(io.StringIO()), self.assertRaises(ValueError) as recusa:
            self.nova(test_reabertura.TEXTO_V2, confirmar_reabertura=previa['confirmar_reabertura'])
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('reconciliacao_refeita', {}))
        self.assertIn('Nada foi gravado', str(recusa.exception))
        self.assertEqual((self.vinculos_da_primeira(), self.historico()), (antes, historico), 'nada foi gravado')
        # A prévia pedida de novo acha a conta guardada pela gravação recusada: mostra o corte, e o que ela mostra é o que se grava.
        de_novo = self.previa(test_reabertura.TEXTO_V2)
        self.assertIs(de_novo['reconciliacao_cortada'], True)
        self.assertEqual(de_novo['reabertas'], [])
        gravado = self.nova(test_reabertura.TEXTO_V2, confirmar_reabertura=de_novo['confirmar_reabertura'])
        self.assertEqual(gravado['estado']['versao'], 2)
        self.assertEqual([a['texto'] for a in gravado['estado']['afirmacoes'] if not a['evidencias']][:1], ['A fonte declara valor 12 milhões.'])

    def test_refeita_sem_corte_a_gravacao_aplica_o_que_a_previa_mostrou(self):
        previa = self.previa(test_reabertura.TEXTO_V2)
        self.empurrar_da_memoria()
        gravado = self.nova(test_reabertura.TEXTO_V2, confirmar_reabertura=previa['confirmar_reabertura'])
        primeira = gravado['estado']['afirmacoes'][0]
        self.assertEqual((primeira['texto'], len(primeira['evidencias']), primeira['reaberta']), ('A fonte declara valor 12 milhões.', 1, True))

    def test_a_conta_que_sai_da_memoria_ja_dentro_da_gravacao_tambem_e_recusada(self):
        """A janela entre a prévia que a própria gravação faz (fora da trava) e a conta sob a trava: a guarda vale nos dois pontos."""
        previa = self.previa(test_reabertura.TEXTO_V2)
        original, chamadas = redacao._reconciliar_uma_vez, []

        def sai_da_memoria_na_segunda(*args, **kwargs):
            chamadas.append(1)
            if len(chamadas) == 2:  # a da trava: a conta saiu da memória e, refeita, o prazo corta
                limpar_contas()
                with patch.object(redacao, '_relogio', Relogio(1)), redirect_stderr(io.StringIO()):
                    return original(*args, **kwargs)
            return original(*args, **kwargs)

        historico = self.historico()
        with patch.object(redacao, '_reconciliar_uma_vez', sai_da_memoria_na_segunda), self.assertRaises(ValueError) as recusa:
            self.nova(test_reabertura.TEXTO_V2, confirmar_reabertura=previa['confirmar_reabertura'])
        self.assertEqual(len(chamadas), 2)
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('reconciliacao_refeita', {}))
        self.assertEqual(self.historico(), historico)


    # A nota da Coruja sobre cf340c05, o contrário: a prévia sai cortada (a frase 1 como nova, sem vínculo), a conta sai da memória, e a gravação
    # a refaz inteira (a frase reaberta, com o vínculo). Grava mais do que a prévia mostrou: também é recusado.

    def cortada_e_inteira_na_gravacao(self, previa, mesa_reiniciada):
        if mesa_reiniciada:  # a memória inteira some: só o token da prévia sabe do corte
            limpar_contas()
        else:
            self.empurrar_da_memoria()
        antes, historico = self.vinculos_da_primeira(), self.historico()
        with self.assertRaises(ValueError) as recusa:
            self.nova(test_reabertura.TEXTO_V2, confirmar_reabertura=previa['confirmar_reabertura'])  # o relógio de verdade: a conta vem inteira
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('reconciliacao_refeita', {}))
        self.assertEqual((self.vinculos_da_primeira(), self.historico()), (antes, historico), 'nada foi gravado')

    def previa_cortada(self):
        with patch.object(redacao, '_relogio', Relogio(1)), redirect_stderr(io.StringIO()):
            previa = self.previa(test_reabertura.TEXTO_V2)
        self.assertIs(previa['reconciliacao_cortada'], True)
        self.assertEqual(previa['reabertas'], [])
        return previa

    def test_o_contrario_a_previa_cortada_e_a_gravacao_inteira_e_recusada(self):
        self.cortada_e_inteira_na_gravacao(self.previa_cortada(), mesa_reiniciada=False)
        de_novo = self.previa(test_reabertura.TEXTO_V2)  # acha a conta inteira guardada pela gravação recusada
        self.assertIs(de_novo['reconciliacao_cortada'], False)
        self.assertEqual([(x['identificador'], x['vinculos_que_seguem']) for x in de_novo['reabertas']], [('AF-alpha-01', 1)])
        primeira = self.nova(test_reabertura.TEXTO_V2, confirmar_reabertura=de_novo['confirmar_reabertura'])['estado']['afirmacoes'][0]
        self.assertEqual((primeira['texto'], len(primeira['evidencias'])), ('A fonte declara valor 12 milhões.', 1))

    def test_o_contrario_depois_de_a_mesa_reiniciar_o_token_da_previa_cortada_nao_confirma(self):
        self.cortada_e_inteira_na_gravacao(self.previa_cortada(), mesa_reiniciada=True)

    def test_o_contrario_ja_dentro_da_gravacao_tambem_e_recusado(self):
        """A prévia que a gravação faz acha a cortada guardada (é o que a pessoa viu); a conta sai da memória antes da trava e volta inteira."""
        previa = self.previa_cortada()
        original, chamadas = redacao._reconciliar_uma_vez, []

        def sai_da_memoria_na_segunda(*args, **kwargs):
            chamadas.append(1)
            if len(chamadas) == 2:
                redacao._RECONCILIACOES.clear()  # só a conta: a marca do corte fica
            return original(*args, **kwargs)

        historico = self.historico()
        with patch.object(redacao, '_reconciliar_uma_vez', sai_da_memoria_na_segunda), self.assertRaises(ValueError) as recusa:
            self.nova(test_reabertura.TEXTO_V2, confirmar_reabertura=previa['confirmar_reabertura'])
        self.assertEqual(len(chamadas), 2)
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('reconciliacao_refeita', {}))
        self.assertEqual(self.historico(), historico)


if __name__ == '__main__':
    unittest.main()
