"""Conferência da redação por afirmação: suporte de cada frase, sinais de exagero e revisão humana.

O texto da reportagem é dividido em afirmações (frases ou orações declarativas), cada uma
com a posição exata no texto enviado. Cada afirmação pode receber vínculos de evidência pelo
contrato do Core (``evidencias.vinculos``), com papel, suporte e tipo de afirmação (natureza).
A conferência compara a afirmação com os trechos das evidências de suporte e aponta, por
regras fixas e sem modelo, onde o texto pode ir além da fonte:

- número ou data que não aparece nas evidências de suporte;
- quantificador mais forte que o da fonte ("todos", "sempre", "nunca");
- causalidade sem suporte ("por causa de", "provocou");
- certeza onde a fonte só atribui ("é" contra "segundo X").

Os sinais são alertas para quem revisa, nunca um julgamento. O estado automático
(``sem_suporte``, ``suporte_parcial`` ou ``suportada``) é recalculado a cada leitura a partir
dos vínculos conferidos contra o original. ``revisada_por_humano`` só existe quando uma conta
autenticada da Mesa registrou a revisão: o evento guarda a conta, e a leitura confere que cada
revisão salva corresponde a um evento daquela conta; sem conta, a revisão é recusada. A IA não
revisa por aqui. Uma nova versão do texto preserva o histórico (eventos encadeados do Core) e
reabre as afirmações alteradas. Nada aqui chama modelo ou rede.
"""
import bisect
from collections import Counter, OrderedDict, deque
from copy import deepcopy
from datetime import datetime, timezone
import difflib
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import sys
import threading
import time
import unicodedata

import caderno
import comparador
from comum import escrever_json, ler_json
import evidencias as ev
import vinculo_ia
import lixeira
from revisao_humana import ESTADOS as ESTADOS_REVISAO_HUMANA

ESTADOS = ('sem_suporte', 'suporte_parcial', 'suportada', 'revisada_por_humano')
# Decisões da revisão humana: as mesmas da conferência de achados (revisao_humana.py), sem "pendente".
DECISOES = tuple(e for e in ESTADOS_REVISAO_HUMANA if e != 'pendente')
TIPOS_SINAL = ('numero_divergente', 'quantificador_mais_forte', 'causalidade_sem_suporte', 'certeza_sem_atribuicao')
PADROES = {'titulo': None, 'texto': None, 'versao': 1, 'afirmacoes': [], 'revisao': None}
ID_AFIRMACAO = r'F[a-f0-9]{32}'
ID_TEXTO = r'C[a-f0-9]{32}'  # prefixo C; W é o ID de documento das capturas web (contrato §5.8)
LIMITE_TEXTO = 50000
LIMITE_AFIRMACOES = 500
SEMELHANCA_REABERTURA = 0.6
CAMPOS_AFIRMACAO = {'id', 'texto', 'texto_sha256', 'inicio', 'fim', 'tipo', 'evidencias', 'revisao_humana',
                    'reaberta', 'anterior_id', 'desde_versao'}
CAMPOS_REVISAO = {'decisao', 'observacao', 'conta_id', 'responsavel', 'sequencia', 'texto_sha256'}
CAMPOS_PEDIDO_REVISAO = {'afirmacao_id', 'decisao', 'observacao', 'conta_id', 'responsavel', 'sequencia'}
# O editor que pede ajuste pode indicar a evidência que sugere: só a referência (sem papel, suporte nem natureza). Quem liga é sempre o repórter.
OPCIONAL_DA_REVISAO = 'evidencia_sugerida'
CAMPOS_EVENTO_REVISAO = {'afirmacao_id', 'decisao', 'conta_id', 'sequencia'}
# Dossiê de verificação (R-DOS-3): o que a frase publicada é, e a justificativa de uma afirmação sem documento. Vão num campo opcional
# da afirmação (``dossie``): o texto e as revisões que já existem seguem válidos sem ele.
TIPOS_ENUNCIADO = ('fato_documentado', 'alegacao_atribuida', 'inferencia', 'calculo', 'opiniao')
TIPOS_JUSTIFICATIVA = ('fonte_protegida', 'fato_notorio', 'opiniao', 'entrevista_gravada_sob_guarda')
CAMPOS_DOSSIE = {'enunciado', 'justificativa'}
CAMPOS_PEDIDO_ENUNCIADO = {'tipo', 'atribuicao', 'calculo'}
CAMPOS_PEDIDO_JUSTIFICATIVA = {'tipo', 'motivo'}
CAMPOS_ATRIBUICAO = {'quem', 'onde', 'identificada_na_materia'}
CAMPOS_CALCULO = {'formula', 'operandos', 'unidade', 'resultado'}
CAMPOS_OPERANDO = {'rotulo', 'valor', 'localizador'}
CAMPOS_MARCA = {'autor', 'origem_autoria', 'sequencia', 'conta_id'}
LIMITE_OPERANDOS = 20

# Abreviações que não encerram frase (comparadas sem acento e em minúsculas).
_ABREVIACOES = {'sr', 'sra', 'srs', 'sras', 'dr', 'dra', 'drs', 'dras', 'prof', 'profa', 'av', 'art', 'arts',
                'inc', 'n', 'no', 'nos', 'num', 'fl', 'fls', 'p', 'pp', 'pag', 'cap', 'ltda', 'cia', 'gov', 'dep',
                'sen', 'min', 'max', 'vol', 'ed', 'op', 'cit', 'aprox', 'tel', 'obs', 'ex', 'eng', 'adv', 'gen', 'cel'}
_FIM_FRASE = re.compile(r'[.!?…]+["\'”»)\]]*(?=\s|$)')
_QUANTIFICADORES = ('todos', 'todas', 'sempre', 'nunca', 'jamais', 'nenhum', 'nenhuma', 'ninguem', 'totalmente',
                    'completamente', 'inteiramente', 'sem excecao', 'absolutamente')
_CAUSAIS = (r'por causa d[eoa]s?', r'provoc\w*', r'caus(?:ou|aram|ar|ando|ara|aria)', r'result(?:ou|aram) em',
            r'lev(?:ou|aram) a', r'devido a', r'em razao d', r'em decorrencia d', r'em consequencia d',
            r'gracas a', r'culpa d', r'por culpa', r'motivad[oa]s? por', r'ocasion(?:ou|aram)')
_ATRIBUICAO = (r'segundo', r'de acordo com', r'conforme', r'afirm\w*', r'declar\w*', r'aleg\w*', r'diss(?:e|eram)',
               r'diz(?:em)?', r'informa(?:ram|ou)?', r'relat(?:a|ou|aram)', r'na avaliacao d', r'na versao d',
               r'sustent(?:a|ou|aram)', r'atribu\w*', r'supostamente', r'teria(?:m)?')


def _sem_acento(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c)).casefold()


def _termos(padroes):
    return re.compile(r'\b(?:' + '|'.join(padroes) + r')\b')


_RE_QUANTIFICADOR = _termos(re.escape(q) for q in _QUANTIFICADORES)
_RE_CAUSAL = _termos(_CAUSAIS)
_RE_ATRIBUICAO = _termos(_ATRIBUICAO)


def _normal(text):
    return ' '.join(text.split())


def _texto_integral(value, field, maximum):
    """Texto validado e preservado como enviado (as posições das afirmações se referem a ele)."""
    caderno._texto(value, field, maximum)
    return value


def _fim_valido(text, end):
    """Um ponto final encerra frase, salvo abreviação conhecida ou inicial de nome ("J. Silva")."""
    punct = text[max(0, end - 80):end].rstrip('"\'”»)]')  # só o fim importa: copiar o texto inteiro a cada frase é quadrático
    if not punct.endswith('.') or punct.endswith('..'):
        return True  # "!", "?", "…" e reticências encerram a frase
    match = re.search(r'(\w+)\.$', punct)
    word = match.group(1) if match else ''
    if _sem_acento(word) in _ABREVIACOES or re.fullmatch(r'[A-ZÀ-Ý]', word):
        return False
    following = text[end:].lstrip()
    return not following or not following[0].islower()


def _segmentos(text):
    """Pedaços ``(inicio, fim, tipo)`` do texto: frases e, dentro delas, orações separadas por ponto e vírgula."""
    pieces = []
    for block in re.finditer(r'[^\n]+', text):
        start = block.start()
        for match in _FIM_FRASE.finditer(text, block.start(), block.end()):
            if _fim_valido(text, match.end()):
                pieces.append((start, match.end()))
                start = match.end()
        if start < block.end():
            pieces.append((start, block.end()))
    result = []
    for begin, end in pieces:
        clauses = list(re.finditer(r'[^;]+;?', text[begin:end]))
        kind = 'oracao' if len(clauses) > 1 else 'frase'
        for clause in clauses:
            a, b = begin + clause.start(), begin + clause.end()
            while a < b and text[a].isspace():
                a += 1
            while b > a and text[b - 1].isspace():
                b -= 1
            if a < b:
                result.append((a, b, kind))
    return result


def dividir(texto):
    """Afirmações candidatas: frases ou orações declarativas com ao menos três palavras.

    Perguntas e fragmentos curtos (títulos de uma ou duas palavras) ficam de fora. Cada item
    traz ``inicio`` e ``fim`` no texto recebido, de modo que ``texto[inicio:fim]`` é a afirmação.
    """
    if not isinstance(texto, str):
        raise ValueError('Texto da reportagem: informe texto válido.')
    result = []
    for begin, end, kind in _segmentos(texto):
        segment = texto[begin:end]
        if segment.rstrip('"\'”»)]').endswith('?') or len(re.findall(r'\w+', segment)) < 3:
            continue
        result.append({'inicio': begin, 'fim': end, 'texto': segment, 'tipo': kind})
    return result


def _id(identificador, versao, indice):
    return 'F' + caderno._hash(['afirmacao', identificador, versao, indice])[:32]


def _digest(text):
    return caderno._hash(['afirmacao', _normal(text)])


def _nova(identificador, versao, indice, segment, **extra):
    return {'id': _id(identificador, versao, indice), 'texto': segment['texto'], 'texto_sha256': _digest(segment['texto']),
            'inicio': segment['inicio'], 'fim': segment['fim'], 'tipo': segment['tipo'], 'evidencias': [],
            'revisao_humana': None, 'reaberta': False, 'anterior_id': None, 'desde_versao': versao, **extra}


JANELA_DA_RECONCILIACAO = 12  # quantas afirmações para cada lado se comparam, nos textos grandes, quando o trecho entre duas âncoras é longo
TETO_DE_PARES = 3_000  # até aqui (afirmações novas sem par × antigas livres) compara tudo; passado disso, só o trecho entre as âncoras
# Na semelhança, uma frase conta no máximo por este tanto de caracteres: a metade do começo e a do fim (a identidade continua pelo hash do texto
# inteiro). Sem o teto, um texto de alfabeto grande, em que nenhum caractere passa de 1% e o autojunk do difflib não descarta nada, custa o quadrado
# do tamanho em cada par (Coruja: 50 mil caracteres, cerca de 20 s). Frase de até este tamanho: o mesmo resultado de antes.
TETO_DA_FRASE_NA_SEMELHANCA = 1_000


def _para_semelhanca(text):
    normal = _normal(text)
    if len(normal) <= TETO_DA_FRASE_NA_SEMELHANCA:
        return normal
    metade = TETO_DA_FRASE_NA_SEMELHANCA // 2
    return normal[:metade] + normal[-metade:]


def _candidatas(i, ancoras_novas, ancoras_antigas, antigas, posicoes_das_antigas, total_antigo, total_novo, todos_os_pares):
    """As afirmações antigas que a frase ``i`` do texto novo pode reabrir. Nos textos que cabem no teto de pares, todas. Nos grandes, as que estão **entre as
    duas âncoras** que cercam a frase (as frases idênticas que já se pareceram, antes e depois dela: uma frase alterada fica onde a antiga estava, entre
    as mesmas vizinhas, mesmo que um bloco inteiro tenha entrado ou saído antes), e, se esse trecho for longo, a janela em torno da posição proporcional
    dentro dele. Uma frase que mudou de lugar para longe das vizinhas vira nova.

    ``posicoes_das_antigas`` é a posição de cada uma de ``antigas`` no texto anterior, na mesma ordem e crescente (as livres seguem a ordem das
    anteriores): o trecho e a janela saem por busca binária, nas mesmas afirmações e na mesma ordem da varredura de antes, sem percorrer todas as
    antigas a cada frase (R2 da Coruja no primeiro uso: com 3.500 frases curtas alteradas, a reconciliação levava 8 s). ``total_antigo``: quantas afirmações
    tinha o texto anterior."""
    if todos_os_pares:
        return antigas
    k = bisect.bisect_left(ancoras_novas, i)  # âncoras antes: [0, k); depois: [k, fim) (a frase ``i`` não é âncora)
    inicio_antigo = ancoras_antigas[k - 1] + 1 if k > 0 else 0
    fim_antigo = ancoras_antigas[k] if k < len(ancoras_antigas) else total_antigo
    inicio_novo = ancoras_novas[k - 1] + 1 if k > 0 else 0
    fim_novo = ancoras_novas[k] if k < len(ancoras_novas) else total_novo
    de, ate = bisect.bisect_left(posicoes_das_antigas, inicio_antigo), bisect.bisect_left(posicoes_das_antigas, fim_antigo)
    if ate - de <= 2 * JANELA_DA_RECONCILIACAO + 1:
        return antigas[de:ate]
    proporcao = (i - inicio_novo) / max(1, fim_novo - inicio_novo)
    esperada = inicio_antigo + round(proporcao * max(0, fim_antigo - inicio_antigo - 1))
    return antigas[bisect.bisect_left(posicoes_das_antigas, esperada - JANELA_DA_RECONCILIACAO, de, ate):
                   bisect.bisect_right(posicoes_das_antigas, esperada + JANELA_DA_RECONCILIACAO, de, ate)]


# R2 da Coruja no primeiro uso (04/12): um texto montado para custar caro dentro do limite (49 frases de 1.000 caracteres, as mesmas letras em outra
# ordem) passa nos dois filtros baratos e levava 17 s nas comparações do difflib. A conta roda na prévia, fora da trava, e a gravação a reaproveita;
# ela só é refeita sob a trava quando a da prévia não serve mais (o estado mudou ou ela saiu do cache), e aí as outras gravações do quadro são
# recusadas enquanto ela dura. As comparações têm um prazo: passado ele, a frase em comparação e as que faltam entram como novas, o lado seguro (nunca
# ficam "com fonte" sem ter, e a revisão das antigas que elas reabririam só se perde com a confirmação da prévia), e a prévia diz que houve corte
# (reconciliacao_cortada), para a tela avisar. O prazo mede o processador da thread (time.thread_time), não o relógio: a espera pela vez (outras
# contas na fila do GIL, outros processos) não entra, mas a disputa do núcleo ainda pesa (a mesma conta variou até 2 vezes com a máquina cheia). O
# valor é 5 s (decisão do Maestro, 04/12): como a conta não segura a trava, o custo de um prazo longo é processador, e as reescritas legítimas pesadas
# passam inteiras. Em segundos de processador, num texto de 50 mil caracteres e 461 frases: edições no lugar, 0,1; palavras trocadas em todas as
# frases, 25%: 0,3 a 0,4; 40%: 1,1 a 1,6; 60%: 2,5 a 3,2; 70%: 3,7 a 4,0; 100%: 4,5 a 4,6. Com a máquina mais cheia, as mais pesadas podem chegar ao
# prazo. O texto montado da Coruja para nele. Se a conta sair do cache entre a prévia e a gravação (a Mesa reinicia, ou seis outras prévias a
# empurram), a gravação a refaz, e um corte ali pode parar em outro ponto: uma frase que a prévia mostrou reaberta, com os vínculos, seria gravada
# como nova, sem eles. O token da prévia não pega isso (reaberta ou removida, a revisão se perde igual), e sem revisão nem há token. Por isso a
# gravação que refez a conta e foi cortada é recusada (``reconciliacao_refeita``), e nada é gravado: a prévia pedida de novo acha a conta guardada e
# mostra o que vai ser gravado (B1 da Coruja sobre 105f4582). O contrário também é recusado (nota da Coruja sobre cf340c05): a prévia saiu
# cortada, a conta saiu da memória, e a gravação a refaz inteira, gravando mais do que a prévia mostrou. Para saber que a prévia foi cortada, a
# chave da conta cortada fica numa lista à parte (_CONTAS_CORTADAS, maior que o cache e só de hashes), e o token da prévia cortada leva o corte,
# o que vale mesmo depois de a Mesa reiniciar. Fica de fora só a prévia cortada sem revisão afetada (sem token) seguida de um reinício da Mesa:
# a gravação refeita inteira grava mais vínculos do que a prévia mostrou, e nenhuma revisão se perde por isso.
PRAZO_DA_RECONCILIACAO = 5.0  # segundos de processador
_relogio = time.thread_time


def _reconciliar(identificador, versao, texto, anteriores, corte=None):
    """Afirmações da nova versão: as idênticas mantêm identidade, vínculos e revisão; as alteradas reabrem.

    O custo importa (a prévia o paga, e a gravação também, sob a trava, quando a conta da prévia não serve mais): cada texto é normalizado uma vez, o
    cálculo caro da semelhança só roda quando os limites baratos (tamanho e letras em comum, que nunca descartam um par que chegaria ao limiar)
    deixam, e nos textos grandes só se comparam as afirmações da janela em torno da posição. O resultado é o mesmo do cálculo completo nos textos que cabem no teto de pares. As idênticas se acham por um índice
    do hash do texto (a primeira livre, na ordem das anteriores), sem varrer as anteriores para cada frase. Passado ``PRAZO_DA_RECONCILIACAO``, as
    afirmações que ainda não se compararam entram como novas; ``corte``, se vier um dicionário, recebe em ``cortadas`` quantas foram assim (0 sem
    corte)."""
    segments = dividir(texto)
    used, result = set(), [None] * len(segments)
    por_hash = {}  # as anteriores de cada texto, na ordem: a primeira livre é a que a busca de uma em uma acharia
    for a in anteriores:
        por_hash.setdefault(a['texto_sha256'], deque()).append(a)
    for i, segment in enumerate(segments):
        fila = por_hash.get(_digest(segment['texto']))
        while fila and fila[0]['id'] in used:
            fila.popleft()
        same = fila.popleft() if fila else None
        if same:
            used.add(same['id'])
            result[i] = {**deepcopy(same), 'texto': segment['texto'], 'inicio': segment['inicio'],
                         'fim': segment['fim'], 'tipo': segment['tipo']}
    pendentes = [i for i, r in enumerate(result) if r is None]
    livres = [a for a in anteriores if a['id'] not in used]
    posicao = {a['id']: n for n, a in enumerate(anteriores)}
    posicoes_livres, total_antigo = [posicao[a['id']] for a in livres], max(posicao.values(), default=-1) + 1
    ancoras = sorted((i, posicao[r['id']]) for i, r in enumerate(result) if r is not None)  # (posição no texto novo, posição no antigo) das idênticas
    ancoras_novas, ancoras_antigas = [x[0] for x in ancoras], [x[1] for x in ancoras]
    normais = {a['id']: _para_semelhanca(a['texto']) for a in livres}
    letras = {k: Counter(v) for k, v in normais.items()}
    todos = len(pendentes) * len(livres) <= TETO_DE_PARES
    prazo, cortada = _relogio() + PRAZO_DA_RECONCILIACAO, None
    comparador = difflib.SequenceMatcher(None)  # o autojunk padrão: sem ele uma frase longa sem ponto leva dezenas de segundos (50 mil caracteres: 39 s)
    for i in pendentes:
        segment = segments[i]
        base = _para_semelhanca(segment['texto'])
        comparador.set_seq2(base)
        letras_base = Counter(base)
        best, score = None, SEMELHANCA_REABERTURA
        for old in _candidatas(i, ancoras_novas, ancoras_antigas, livres, posicoes_livres, total_antigo, len(segments), todos):
            if old['id'] in used:
                continue
            velho = normais[old['id']]
            soma = len(velho) + len(base)
            if not soma or 2 * min(len(velho), len(base)) < score * soma:
                continue
            menor, maior = (letras_base, letras[old['id']]) if len(letras_base) <= len(letras[old['id']]) else (letras[old['id']], letras_base)
            if 2 * sum(min(v, maior.get(k, 0)) for k, v in menor.items()) < score * soma:
                continue
            if _relogio() > prazo:
                cortada = i  # esta frase também: o melhor achado até aqui pode não ser o melhor de todos
                break
            comparador.set_seq1(velho)
            ratio = comparador.ratio()
            if ratio >= score:
                best, score = old, ratio
        if cortada is not None:
            break
        if best:
            # Afirmação alterada: os vínculos seguem para conferência; a revisão humana não vale para o texto novo.
            used.add(best['id'])
            result[i] = _nova(identificador, versao, i, segment, evidencias=deepcopy(best['evidencias']),
                              reaberta=True, anterior_id=best['id'])
        else:
            result[i] = _nova(identificador, versao, i, segment)
    restantes = pendentes[pendentes.index(cortada):] if cortada is not None else []
    for i in restantes:
        result[i] = _nova(identificador, versao, i, segments[i])
    if restantes:
        print(f'Conferência da redação: a reconciliação passou do prazo de {PRAZO_DA_RECONCILIACAO:g} s de processador; {len(restantes)} de '
              f'{len(pendentes)} afirmações alteradas entraram como novas, sem comparar.', file=sys.stderr, flush=True)
    if corte is not None:
        corte['cortadas'] = len(restantes)
    return result


_RECONCILIACOES: 'OrderedDict' = OrderedDict()
_TRAVA_DAS_RECONCILIACOES = threading.Lock()
_CONTAS_CORTADAS: OrderedDict = OrderedDict()  # as chaves das contas cortadas: a gravação que refaz a conta sabe que a prévia foi


def _reconciliar_uma_vez(identificador, versao, texto, anteriores, corte=None):
    """A reconciliação, feita uma vez só para a prévia e para a gravação: o resultado fica guardado, pela chave (texto, versão, o estado de onde
    parte e o texto novo), e quem pede depois o recebe pronto, sem refazer a conta sob a trava exclusiva. O corte do prazo fica guardado junto:
    ``corte``, se vier um dicionário, recebe em ``cortadas`` quantas alteradas entraram como novas sem comparar e em ``refeita`` se a conta foi feita
    agora (``False`` quando veio guardada); refeita, ``cortada_antes`` diz se uma conta anterior com a mesma chave tinha sido cortada."""
    chave = (identificador, versao, hashlib.sha256(texto.encode('utf-8')).hexdigest(),
             hashlib.sha256(json.dumps(anteriores, sort_keys=True, default=str).encode('utf-8')).hexdigest())  # as afirmações inteiras: vínculos e revisão entram na conta
    with _TRAVA_DAS_RECONCILIACOES:
        if chave in _RECONCILIACOES:
            _RECONCILIACOES.move_to_end(chave)
            guardado, cortadas = _RECONCILIACOES[chave]
            if corte is not None:
                corte.update(cortadas=cortadas, refeita=False)
            return deepcopy(guardado)
    contagem = {}
    resultado = _reconciliar(identificador, versao, texto, anteriores, corte=contagem)
    cortadas = contagem.get('cortadas', 0)
    with _TRAVA_DAS_RECONCILIACOES:
        _RECONCILIACOES[chave] = (deepcopy(resultado), cortadas)
        while len(_RECONCILIACOES) > 6:
            _RECONCILIACOES.popitem(last=False)
        cortada_antes = _CONTAS_CORTADAS.pop(chave, False)
        if cortadas:  # a guardada agora é a cortada; uma inteira guardada tira a marca, e a próxima prévia já a mostra
            _CONTAS_CORTADAS[chave] = True
            while len(_CONTAS_CORTADAS) > 512:
                _CONTAS_CORTADAS.popitem(last=False)
    if corte is not None:
        corte.update(cortadas=cortadas, refeita=True, cortada_antes=cortada_antes)
    return resultado


def _recusar_conta_refeita_e_cortada(corte, previa_cortada=False):
    """A gravação não grava uma reconciliação que ela mesma refez quando o prazo cortou a refeita ou a da prévia: uma pode não ser a outra (B1 da
    Coruja e a nota dela sobre cf340c05). ``previa_cortada``: o token que a pessoa mandou é o da prévia cortada."""
    if corte.get('refeita') and (corte.get('cortadas') or corte.get('cortada_antes') or previa_cortada):
        raise ValueError('Reconciliação refeita na gravação: a conta desta versão saiu da memória depois da prévia, e a refeita pode não ser o que '
                         'a prévia mostrou (o prazo cortou uma delas). Peça a prévia de novo e confirme. Nada foi gravado.')


PEDIDOS = ('precisa_de_ajuste', 'sem_suporte_suficiente')


def _pedidos_abertos(history, state) -> tuple[dict, list]:
    """Os pedidos de ajuste abertos (fluxo do editor, P54: o editor comenta e o repórter ajusta; **só o editor fecha**).

    Cada frase tem uma linhagem: a que a reabre (``anterior_id``) é da mesma. Pedido aberto é a última revisão humana da linhagem quando a
    decisão foi ``precisa_de_ajuste`` ou ``sem_suporte_suficiente``: nenhuma revisão ``conferida_no_original`` veio depois. Uma nova versão
    do texto não fecha o pedido, nem quando a frase some ou é reescrita tão diferente que a reconciliação não a liga à nova (semelhança
    abaixo de ``SEMELHANCA_REABERTURA``): sem frase sucessora o pedido segue aberto, ligado à frase original, até o editor revisá-lo.

    Devolve ``(abertos, sem_frase)``: ``abertos`` por afirmação da versão atual; ``sem_frase``, a lista dos pedidos cuja frase não está mais
    no texto (``marca: frase_retirada``, com ``frase_origem``). Vem dos eventos salvos, sem abrir nenhuma fonte."""
    por_id = {}
    for event in history:
        for claim in event['estado']['afirmacoes']:
            por_id[claim['id']] = claim

    def linhagem(identificador):
        visto, atual = set(), identificador
        while atual and atual not in visto and (por_id.get(atual) or {}).get('anterior_id'):
            visto.add(atual)
            atual = por_id[atual]['anterior_id']
        return atual

    ultima = {}
    for event in history:
        revisao = event['estado']['revisao']
        if revisao:
            ultima[linhagem(revisao['afirmacao_id'])] = (event, revisao)
    atuais = {linhagem(claim['id']): claim for claim in state['afirmacoes']}
    abertos, sem_frase = {}, []
    for origem, (evento, revisao) in ultima.items():
        if revisao['decisao'] not in PEDIDOS:
            continue
        frase = next((c for c in evento['estado']['afirmacoes'] if c['id'] == revisao['afirmacao_id']), None) or {}
        marca = frase.get('revisao_humana') or {}
        pedido = {'decisao': revisao['decisao'], 'observacao': marca.get('observacao', ''), 'responsavel': marca.get('responsavel'),
                  'conta_id': revisao['conta_id'], 'sequencia': evento['sequencia'], 'versao': evento['estado']['versao'],
                  'em_utc': evento['em_utc'], OPCIONAL_DA_REVISAO: marca.get(OPCIONAL_DA_REVISAO)}
        if origem in atuais:
            abertos[atuais[origem]['id']] = pedido
        else:
            sem_frase.append({**pedido, 'afirmacao_id': revisao['afirmacao_id'], 'frase_origem': frase.get('texto'), 'marca': 'frase_retirada'})
    sem_frase.sort(key=lambda p: p['sequencia'])
    return abertos, sem_frase


def _atribuicao(valor):
    if (not isinstance(valor, dict) or set(valor) - CAMPOS_ATRIBUICAO or not {'quem', 'identificada_na_materia'} <= set(valor)
            or type(valor['identificada_na_materia']) is not bool):
        raise ValueError('Alegação atribuída: informe quem disse, onde (opcional) e se a pessoa é identificada na matéria.')
    return {'quem': ev.texto(valor['quem'], 'Quem disse', 200), 'onde': ev.texto(valor.get('onde', ''), 'Onde foi dito', 300, vazio=True),
            'identificada_na_materia': valor['identificada_na_materia']}


def _calculo(valor):
    if (not isinstance(valor, dict) or set(valor) != CAMPOS_CALCULO or not isinstance(valor['operandos'], list)
            or not 1 <= len(valor['operandos']) <= LIMITE_OPERANDOS):
        raise ValueError(f'Cálculo: informe a fórmula, de 1 a {LIMITE_OPERANDOS} operandos, a unidade e o resultado.')
    operandos = []
    for operando in valor['operandos']:
        if not isinstance(operando, dict) or set(operando) - CAMPOS_OPERANDO or not {'rotulo', 'valor'} <= set(operando):
            raise ValueError('Operando do cálculo inválido: informe o rótulo, o valor e, se houver, o localizador.')
        operandos.append({'rotulo': ev.texto(operando['rotulo'], 'Rótulo do operando', 100),
                          'valor': ev.texto(operando['valor'], 'Valor do operando', 100),
                          'localizador': ev.texto(operando.get('localizador', ''), 'Localizador do operando', 200, vazio=True)})
    return {'formula': ev.texto(valor['formula'], 'Fórmula', 500), 'operandos': operandos,
            'unidade': ev.texto(valor['unidade'], 'Unidade', 40), 'resultado': ev.texto(valor['resultado'], 'Resultado', 100)}


def _marca(quem, sequencia):
    return {'autor': quem['autor'], 'origem_autoria': quem['origem_autoria'], 'sequencia': sequencia,
            **({'conta_id': quem['conta_id']} if 'conta_id' in quem else {})}


def _dossie_valido(dossie):
    """Forma salva do campo ``dossie`` de uma afirmação (reaplicada a cada evento lido)."""
    if not isinstance(dossie, dict) or set(dossie) != CAMPOS_DOSSIE:
        raise ValueError('Dossiê da afirmação preservado inválido.')
    for nome in CAMPOS_DOSSIE:
        item = dossie[nome]
        if item is None:
            continue
        marca = item.get('marca') if isinstance(item, dict) else None
        if (not isinstance(marca, dict) or not {'autor', 'origem_autoria', 'sequencia'} <= set(marca) or set(marca) - CAMPOS_MARCA
                or marca['origem_autoria'] not in caderno.ORIGENS_AUTORIA or type(marca['sequencia']) is not int or marca['sequencia'] < 1
                or not isinstance(marca['autor'], str) or ('conta_id' in marca and not isinstance(marca['conta_id'], str))):
            raise ValueError('Dossiê da afirmação preservado inválido (autoria).')
    enunciado, justificativa = dossie['enunciado'], dossie['justificativa']
    if enunciado is not None:
        if set(enunciado) != CAMPOS_PEDIDO_ENUNCIADO | {'marca'} or enunciado['tipo'] not in TIPOS_ENUNCIADO:
            raise ValueError('Tipo de enunciado preservado inválido.')
        if (enunciado['tipo'] == 'alegacao_atribuida') != (enunciado['atribuicao'] is not None):
            raise ValueError('Tipo de enunciado preservado inválido (atribuição).')
        if (enunciado['tipo'] == 'calculo') != (enunciado['calculo'] is not None):
            raise ValueError('Tipo de enunciado preservado inválido (cálculo).')
        if enunciado['atribuicao'] is not None:
            _atribuicao(enunciado['atribuicao'])
        if enunciado['calculo'] is not None:
            _calculo(enunciado['calculo'])
    if justificativa is not None:
        if set(justificativa) != CAMPOS_PEDIDO_JUSTIFICATIVA | {'marca'} or justificativa['tipo'] not in TIPOS_JUSTIFICATIVA:
            raise ValueError('Justificativa preservada inválida.')
        ev.texto(justificativa['motivo'], 'Motivo da justificativa', 500)


def _recusar_justificativa_com_suporte(root, case, claim, pedido):
    """A justificativa do editor é para a afirmação que não tem documento (fonte protegida, fato notório, opinião, entrevista sob guarda). Uma
    justificativa **nova** numa afirmação com suporte documental é recusada, com código próprio (``justificativa_com_suporte_documental``); retirar
    a que já existe (``justificativa`` nula) é sempre aceito, mesmo depois de a afirmação ganhar documento."""
    if not isinstance(pedido, dict) or pedido.get('justificativa') is None:
        return
    if 'justificativa' not in pedido:
        return
    if any(x['estado'] == 'conferida' and x['papel'] == 'suporte' for x in ev.conferir_vinculos(root, case, claim['evidencias'], {})):
        raise ValueError('A justificativa do editor vale só para afirmação sem suporte documental: esta afirmação tem documento ligado. '
                         'Retire a justificativa que já existe, se houver.')


def _aplicar_dossie(claim, pedido):
    """``pedido``: ``{enunciado: {tipo, atribuicao?, calculo?, marca}}`` ou ``{justificativa: {tipo, motivo, marca} | None}``.
    Mudar o enunciado não mexe na justificativa, e o contrário."""
    if not isinstance(pedido, dict) or len(pedido) != 1 or set(pedido) - CAMPOS_DOSSIE:
        raise ValueError('Dossiê da afirmação: envie o tipo de enunciado ou a justificativa.')
    atual = claim.get('dossie') or {'enunciado': None, 'justificativa': None}
    nome, valor = next(iter(pedido.items()))
    if nome == 'enunciado':
        if not isinstance(valor, dict) or set(valor) != CAMPOS_PEDIDO_ENUNCIADO | {'marca'}:
            raise ValueError('Tipo de enunciado inválido.')
        tipo = valor['tipo']
        if tipo not in TIPOS_ENUNCIADO:
            raise ValueError('Escolha o tipo de enunciado: fato documentado, alegação atribuída, inferência, cálculo ou opinião.')
        if tipo == 'alegacao_atribuida':
            novo = {'tipo': tipo, 'atribuicao': _atribuicao(valor['atribuicao']), 'calculo': None}
        elif tipo == 'calculo':
            novo = {'tipo': tipo, 'atribuicao': None, 'calculo': _calculo(valor['calculo'])}
        else:
            if valor['atribuicao'] is not None or valor['calculo'] is not None:
                raise ValueError('A atribuição vale só para a alegação atribuída, e o cálculo só para o cálculo.')
            novo = {'tipo': tipo, 'atribuicao': None, 'calculo': None}
    else:
        if valor is None:
            novo = None
        else:
            if not isinstance(valor, dict) or set(valor) != CAMPOS_PEDIDO_JUSTIFICATIVA | {'marca'} or valor['tipo'] not in TIPOS_JUSTIFICATIVA:
                raise ValueError('Justificativa: escolha fonte protegida, fato notório, opinião ou entrevista gravada sob guarda, com o motivo.')
            novo = {'tipo': valor['tipo'], 'motivo': ev.texto(valor['motivo'], 'Motivo da justificativa', 500)}
    anterior = atual[nome]
    sem_marca = lambda item: None if item is None else {k: v for k, v in item.items() if k != 'marca'}
    if sem_marca(anterior) == novo:
        raise ValueError('Nada mudou nesta afirmação.' if novo is not None else 'Esta afirmação não tem justificativa para retirar.')
    claim['dossie'] = {**atual, nome: None if novo is None else {**novo, 'marca': valor['marca']}}


def _afirmacao(state, identifier):
    found = None
    if isinstance(identifier, str) and re.fullmatch(ID_AFIRMACAO, identifier):
        found = next((a for a in state['afirmacoes'] if a['id'] == identifier), None)
    if found is None:
        raise ValueError('Afirmação não encontrada nesta versão do texto.')
    return found


def _revisar(state, request):
    if not isinstance(request, dict) or set(request) - {OPCIONAL_DA_REVISAO} != CAMPOS_PEDIDO_REVISAO:
        raise ValueError('Revisão humana inválida.')
    if request['decisao'] not in DECISOES:
        raise ValueError('Escolha uma decisão de revisão válida.')
    if (isinstance(request['afirmacao_id'], str) and re.fullmatch(ID_AFIRMACAO, request['afirmacao_id'])
            and not any(a['id'] == request['afirmacao_id'] for a in state['afirmacoes'])):
        # O pedido cuja frase saiu do texto: o editor o fecha com uma revisão (``revisar`` confere que o pedido existe e está aberto).
        if request['decisao'] != 'conferida_no_original' or OPCIONAL_DA_REVISAO in request:
            raise ValueError('O pedido de uma frase que saiu do texto só se fecha com "conferida no original".')
        state['revisao'] = {'afirmacao_id': request['afirmacao_id'], 'decisao': request['decisao'], 'conta_id': request['conta_id'],
                            'sequencia': request['sequencia']}
        return
    claim = _afirmacao(state, request['afirmacao_id'])
    if request['decisao'] == 'conferida_no_original' and not any(x['papel'] == 'suporte' for x in claim['evidencias']):
        raise ValueError('Esta afirmação não tem evidência de suporte vinculada. Registre ajuste ou suporte '
                         'insuficiente, conforme sua avaliação.')
    review = {'decisao': request['decisao'], 'observacao': ev.texto(request['observacao'], 'Observação', 500, vazio=True),
              'conta_id': request['conta_id'], 'responsavel': request['responsavel'],
              'sequencia': request['sequencia'], 'texto_sha256': claim['texto_sha256']}
    if OPCIONAL_DA_REVISAO in request:
        if request['decisao'] not in PEDIDOS:
            raise ValueError('A evidência sugerida só vale quando o editor pede ajuste ou diz que falta suporte.')
        review[OPCIONAL_DA_REVISAO] = ev.referencia(request[OPCIONAL_DA_REVISAO])
    same = lambda mark: {k: v for k, v in mark.items() if k != 'sequencia'}
    if claim['revisao_humana'] and same(claim['revisao_humana']) == same(review):
        raise ValueError('Nada mudou na revisão desta afirmação.')
    claim.update(revisao_humana=review, reaberta=False)
    state['revisao'] = {'afirmacao_id': claim['id'], 'decisao': review['decisao'], 'conta_id': review['conta_id'],
                        'sequencia': review['sequencia']}


def _normalizar(root, case, data, atual, identificador):
    if atual is None:
        if set(data) != {'titulo', 'texto'}:
            raise ValueError('Campos inválidos no registro.')
        text = _texto_integral(data['texto'], 'Texto da reportagem', LIMITE_TEXTO)
        state = {'titulo': ev.texto(data['titulo'], 'Título do texto', 300), 'texto': text, 'versao': 1,
                 'afirmacoes': [_nova(identificador, 1, i, s) for i, s in enumerate(dividir(text))], 'revisao': None}
        _regras(state)
        return state
    atual = {k: atual[k] for k in PADROES}  # sem origem_autoria/atualizado_em_utc, que o Core acrescenta
    state = deepcopy(atual)
    state['revisao'] = None
    keys = set(data)
    if keys and keys <= {'titulo', 'texto'}:
        if 'titulo' in data:
            state['titulo'] = ev.texto(data['titulo'], 'Título do texto', 300)
        if 'texto' in data and _texto_integral(data['texto'], 'Texto da reportagem', LIMITE_TEXTO) != atual['texto']:
            state['versao'] = atual['versao'] + 1
            state['texto'] = data['texto']
            corte = {}
            state['afirmacoes'] = _reconciliar_uma_vez(identificador, state['versao'], data['texto'], atual['afirmacoes'], corte)
            _recusar_conta_refeita_e_cortada(corte)  # saiu da memória entre a prévia da gravação e a trava
        if state == {**atual, 'revisao': None}:
            raise ValueError('Nada mudou no texto: envie uma nova versão ou outro título.')
    elif keys == {'afirmacoes'}:
        patch = data['afirmacoes']
        if isinstance(patch, list) and len(patch) == 1 and isinstance(patch[0], dict) and set(patch[0]) == {'id', 'dossie'}:
            claim = _afirmacao(state, patch[0]['id'])
            _recusar_justificativa_com_suporte(root, case, claim, patch[0]['dossie'])
            _aplicar_dossie(claim, patch[0]['dossie'])  # tipo de enunciado ou justificativa
            _regras(state)
            return state
        if (not isinstance(patch, list) or len(patch) != 1 or not isinstance(patch[0], dict)
                or set(patch[0]) not in ({'id', 'evidencias'}, {'id', 'evidencias', 'por'})):
            raise ValueError('Vínculos da afirmação inválidos.')
        claim = _afirmacao(state, patch[0]['id'])
        links = ev.vinculos(root, case, patch[0]['evidencias'])
        # O que a IA disse (a revisão da evidência, quando ela é da IA) e o que a pessoa mudou, com quem e quando: o dossiê separa um do outro.
        # Quem ligou fica no próprio evento (autor, hora): o histórico é a prova, e o dossiê o lê de lá.
        por = patch[0].get('por')
        quem = {'autor': por['autor'], **({'conta_id': por['conta_id']} if 'conta_id' in por else {})} if isinstance(por, dict) else {'autor': 'Autor não registrado'}
        escolhas = ev._ESCOLHAS.get() or {}
        vinculo_ia.registrar(root, case, links, claim['evidencias'], quem, datetime.now(timezone.utc).isoformat(), ev.chave,
                             [escolhas.get(ev.identidade(link)) for link in links])
        if links == claim['evidencias']:
            raise ValueError('Nada mudou nos vínculos desta afirmação.')
        # Mudar as evidências reabre a afirmação: a revisão humana anterior não cobre o novo suporte.
        claim.update(evidencias=links, reaberta=bool(claim['revisao_humana']) or claim['reaberta'], revisao_humana=None)
    elif keys == {'revisao'}:
        _revisar(state, data['revisao'])
    else:
        raise ValueError('Campos inválidos no registro.')
    _regras(state)
    return state


def _regras(state):
    """Regras puras, reaplicadas pelo Core na leitura de cada evento do histórico."""
    ev.texto(state['titulo'], 'Título do texto', 300)
    text = state['texto']
    caderno._texto(text, 'Texto da reportagem', LIMITE_TEXTO)
    if type(state['versao']) is not int or state['versao'] < 1:
        raise ValueError('Versão do texto inválida.')
    claims = state['afirmacoes']
    if not isinstance(claims, list) or len(claims) > LIMITE_AFIRMACOES:
        raise ValueError(f'O texto tem mais de {LIMITE_AFIRMACOES} afirmações; divida a conferência em partes.')
    seen = set()
    for claim in claims:
        if (not isinstance(claim, dict) or set(claim) not in (CAMPOS_AFIRMACAO, CAMPOS_AFIRMACAO | {'dossie'})
                or not re.fullmatch(ID_AFIRMACAO, str(claim['id']))):
            raise ValueError('Afirmação preservada inválida.')
        if 'dossie' in claim:
            _dossie_valido(claim['dossie'])
        if claim['id'] in seen:
            raise ValueError('Afirmação repetida no texto.')
        seen.add(claim['id'])
        begin, end = claim['inicio'], claim['fim']
        if (type(begin) is not int or type(end) is not int or not 0 <= begin < end <= len(text)
                or text[begin:end] != claim['texto'] or claim['texto_sha256'] != _digest(claim['texto'])
                or claim['tipo'] not in ('frase', 'oracao') or type(claim['reaberta']) is not bool
                or type(claim['desde_versao']) is not int or not 1 <= claim['desde_versao'] <= state['versao']
                or claim['anterior_id'] is not None and not re.fullmatch(ID_AFIRMACAO, str(claim['anterior_id']))):
            raise ValueError('Afirmação preservada inválida (posição ou texto divergente).')
        if not isinstance(claim['evidencias'], list) or len(claim['evidencias']) > ev.MAXIMO_VINCULOS:
            raise ValueError('Vínculos da afirmação inválidos.')
        for link in claim['evidencias']:
            ev.validar_vinculo_salvo(link)
        review = claim['revisao_humana']
        if review is not None and (not isinstance(review, dict) or set(review) - {OPCIONAL_DA_REVISAO} != CAMPOS_REVISAO
                                   or review['decisao'] not in DECISOES or review['texto_sha256'] != claim['texto_sha256']
                                   or not isinstance(review['conta_id'], str) or not review['conta_id']
                                   or not isinstance(review['responsavel'], str)
                                   or type(review['sequencia']) is not int or review['sequencia'] < 1):
            raise ValueError('Revisão humana preservada inválida.')
    event_review = state['revisao']
    if event_review is not None:
        if not isinstance(event_review, dict) or set(event_review) != CAMPOS_EVENTO_REVISAO:
            raise ValueError('Revisão humana preservada inválida.')
        if 'origem_autoria' in state and state['origem_autoria'] != caderno.AUTORIA_CONTA:
            raise ValueError('A revisão humana exige uma conta autenticada da Mesa.')


COLECAO = ev.Colecao('redacao', 'C',PADROES, _normalizar, _regras, 'conferência da redação')
CAMPOS_BASE = {'caso', 'requisicao_id', 'autor', 'observacao'}
_DIVERGENTE = ('Histórico do registro divergente (revisão humana sem ação de conta correspondente); '
               'nenhuma atualização foi aplicada.')


def _conferir_revisoes(record):
    """Toda revisão humana salva precisa corresponder a um evento da mesma conta, com a mesma decisão."""
    history = record['historico']
    for event in history:
        state = event['estado']
        review = state['revisao']
        if review and (event.get('conta_id') != review['conta_id'] or review['sequencia'] != event['sequencia']
                       or event['origem_autoria'] != caderno.AUTORIA_CONTA):
            raise ValueError(_DIVERGENTE)
        for claim in state['afirmacoes']:
            mark = claim['revisao_humana']
            if not mark:
                continue
            origin = history[mark['sequencia'] - 1]['estado']['revisao'] if mark['sequencia'] <= event['sequencia'] else None
            if (not origin or origin['afirmacao_id'] != claim['id'] or origin['conta_id'] != mark['conta_id']
                    or origin['decisao'] != mark['decisao']):
                raise ValueError(_DIVERGENTE)
    return record


def detalhe(root, case, identifier):
    return _conferir_revisoes(COLECAO.detalhe(root, case, identifier))


def listar(root, case):
    result = []
    for item in COLECAO.listar(root, case):
        if not item['divergente']:
            try:
                _conferir_revisoes(item)
            except ValueError as exc:
                item = {**item, 'estado': None, 'historico': [], 'divergente': True, 'erro': str(exc)}
        result.append(item)
    return result


@lixeira.leitura_da_exportacao
def itens_da_conta(root, conta, casos):
    """What the account created in the newsroom check, for its own data export (E4b-2b of Contas; Viga, with the
    Maestro's consent): ``[{tipo, caso, criado_em, id}]``, only in ``casos`` (those it reaches, as the caller says):
    ``conferencia`` for a record it created (its first event is of this account; id: the record's) and
    ``revisao_afirmacao`` for each claim review it made (id: ``<record>:<event sequence>``). Never the text, the
    observation or a name. Cases in the trash stay out. A record whose history cannot be read raises ValueError
    (the export says it is incomplete), since whose actions it holds is unknown."""
    casos, _ = lixeira.casos_da_exportacao(root, conta, casos)
    itens = []
    for case in casos:
        for record in listar(root, case):
            if record.get('divergente'):
                raise ValueError('Registro da conferência da redação ilegível.')
            for event in record.get('historico') or []:
                if event.get('conta_id') != conta or event.get('origem_autoria') != caderno.AUTORIA_CONTA:
                    continue
                sequencia = event.get('sequencia')
                if type(sequencia) is not int or sequencia < 1:
                    raise ValueError('Evento da conferência da redação fora do esperado.')
                if sequencia == 1:
                    itens.append(lixeira.item_exportado('conferencia', case, event.get('em_utc'), record.get('id')))
                if ((event.get('estado') or {}).get('revisao') or {}).get('sequencia') == sequencia:
                    itens.append(lixeira.item_exportado('revisao_afirmacao', case, event.get('em_utc'),
                                                        f"{record.get('id')}:{sequencia}"))
    return itens


def _campos(data, extra):
    if not isinstance(data, dict) or set(data) - CAMPOS_BASE - extra:
        raise ValueError('Campos inválidos no registro.')


def _sem_cr(data):
    return {**data, 'texto': data['texto'].replace('\r\n', '\n')} if isinstance(data.get('texto'), str) else data


def criar(root, data, conta=None):
    """``{caso, requisicao_id, autor, observacao?, titulo, texto}`` → registro com as afirmações da versão 1."""
    _campos(data, {'titulo', 'texto'})
    registro = COLECAO.salvar(root, _sem_cr(data), 'criar', conta)
    _registrar_ordem(root, data.get('caso'), registro['id'])
    return _conferir_revisoes(registro)


def _revisao_perdida(claim, historico):
    """A revisão humana que uma afirmação perde quando reabre ou sai do texto: quem, o quê e quando (``None`` se não tinha)."""
    revisao = claim.get('revisao_humana')
    if not revisao:
        return None
    evento = historico[revisao['sequencia'] - 1]
    return {'decisao': revisao['decisao'], 'por': revisao.get('responsavel'), 'em_utc': evento['em_utc'], 'observacao': revisao.get('observacao') or None}


def token_da_reabertura(texto_id, versao_atual, revisoes, texto, titulo, cortada=False) -> str:
    """A confirmação da reabertura: o hash do conjunto **ordenado** das revisões que a nova versão apaga (cada uma pelo id da afirmação e a sequência do
    evento da revisão), mais o texto e o título que vão ser gravados. A prévia o devolve; a gravação o recalcula sobre o que de fato vai gravar e exige
    igualdade: uma prévia velha (outro texto, outro título, outras revisões) nunca confirma o que não mostrou. A prévia que o prazo cortou leva o
    corte (``cortada``): a gravação que refaz a conta inteira não a confirma (nota da Coruja sobre cf340c05)."""
    corpo = json.dumps({'texto_id': texto_id, 'versao': versao_atual, 'revisoes': sorted(revisoes),
                        'texto_sha256': hashlib.sha256(texto.encode('utf-8')).hexdigest(),
                        'titulo_sha256': hashlib.sha256(titulo.encode('utf-8')).hexdigest(),
                        **({'reconciliacao_cortada': True} if cortada else {})}, sort_keys=True)
    return hashlib.sha256(corpo.encode('utf-8')).hexdigest()


def previa_nova_versao(root, case, texto_id, texto, titulo=None, *, _reconciliacao=None) -> dict:
    """``redacao-nova-versao-previa``: o que acontece com cada afirmação se este texto virar a próxima versão, sem gravar nada: as que **ficam**
    (iguais: mantêm vínculos e revisão), as **reabertas** (alteradas: os vínculos seguem, a revisão humana não vale para o texto novo), as
    **novas** e as **removidas** (a revisão delas se perde, e o pedido de ajuste aberto também, porque a frase sai). ``revisoes_afetadas`` é o número a
    mostrar; ``confirmar_reabertura`` é o **token** a mandar de volta para confirmar (``None`` se nenhuma revisão se perde): vale só para este texto, este
    título e este conjunto de revisões. ``titulo``: o que vai ser gravado (o atual, se omitido). ``reconciliacao_cortada``: o prazo da reconciliação
    passou, e parte das alteradas entrou como nova sem comparar; a tela avisa a pessoa (o campo é só verdadeiro ou falso, sem texto).
    ``_reconciliacao`` (só da gravação, fora da resposta): recebe ``cortadas`` e ``refeita`` da conta."""
    record = detalhe(root, case, texto_id)
    atual = record['estado']
    historico = record['historico']
    novo_texto = _texto_integral(_sem_cr({'texto': texto})['texto'], 'Texto da reportagem', LIMITE_TEXTO)
    identificadores = _identificadores(case, _ordem_do_texto(root, case, texto_id), historico)
    pedidos, _ = _pedidos_abertos(historico, atual)
    antigas = {a['id']: a for a in atual['afirmacoes']}
    corte = {'cortadas': 0, 'refeita': False} if _reconciliacao is None else _reconciliacao
    corte.update(cortadas=0, refeita=False)  # quantas alteradas o prazo da reconciliação deu como novas, sem comparar; e se a conta foi feita agora
    if novo_texto != atual['texto']:
        novas = _reconciliar_uma_vez(texto_id, atual['versao'] + 1, novo_texto, atual['afirmacoes'], corte)
    else:
        novas = deepcopy(atual['afirmacoes'])
    ficam, reabertas, inseridas, ids_novos, revisoes = [], [], [], set(), []
    titulo_final = atual['titulo'] if titulo is None else ev.texto(titulo, 'Título do texto', 300)
    for n in novas:
        ids_novos.add(n['id'])
        if n['id'] in antigas:
            ficam.append({'identificador': identificadores[n['id']], 'frase': n['texto']})
        elif n.get('anterior_id') in antigas:
            velha = antigas[n['anterior_id']]
            ids_novos.add(n['anterior_id'])
            if velha.get('revisao_humana'):
                revisoes.append(f'{velha["id"]}#{velha["revisao_humana"]["sequencia"]}')
            reabertas.append({'identificador': identificadores[velha['id']], 'frase_anterior': velha['texto'], 'frase_nova': n['texto'],
                              'perde_a_revisao': _revisao_perdida(velha, historico), 'vinculos_que_seguem': len(velha['evidencias']),
                              'pedido_de_ajuste_aberto': velha['id'] in pedidos})
        else:
            inseridas.append({'frase': n['texto']})
    removidas = [{'identificador': identificadores[a['id']], 'frase': a['texto'], 'perde_a_revisao': _revisao_perdida(a, historico),
                  'perde_os_vinculos': len(a['evidencias']),  # a frase sai do texto e leva os vínculos com ela (a reaberta os mantém)
                  'pedido_de_ajuste_aberto': a['id'] in pedidos} for i, a in antigas.items() if i not in ids_novos]
    revisoes += [f'{a["id"]}#{a["revisao_humana"]["sequencia"]}' for i, a in antigas.items() if i not in ids_novos and a.get('revisao_humana')]
    afetadas = sum(1 for x in (*reabertas, *removidas) if x['perde_a_revisao'])
    corte['token_se_cortada'] = token_da_reabertura(texto_id, atual['versao'], revisoes, novo_texto, titulo_final.strip(), True) if afetadas else None
    return {'caso': case, 'id': texto_id, 'versao_atual': atual['versao'], 'versao_nova': atual['versao'] + (1 if novo_texto != atual['texto'] else 0),
            'texto_mudou': novo_texto != atual['texto'], 'ficam': ficam, 'reabertas': reabertas, 'novas': inseridas, 'removidas': removidas,
            'revisoes_afetadas': afetadas, 'precisa_confirmar': afetadas > 0, 'reconciliacao_cortada': corte['cortadas'] > 0,
            'confirmar_reabertura': token_da_reabertura(texto_id, atual['versao'], revisoes, novo_texto, titulo_final.strip(), corte['cortadas'] > 0)
            if afetadas else None}


def nova_versao(root, data, conta=None):
    """``{…, id, anterior_sha256, texto?, titulo?, confirmar_reabertura?}``: afirmações iguais mantêm vínculos e revisão; as alteradas reabrem. Se a
    nova versão apaga a revisão humana de alguma afirmação (a reabre ou a remove), o pedido só passa com ``confirmar_reabertura`` igual ao número de
    revisões afetadas (a ``redacao-nova-versao-previa`` o diz): do contrário, ``reabertura_pendente``, e nada é gravado."""
    _campos(data, {'id', 'anterior_sha256', 'titulo', 'texto', 'confirmar_reabertura'})
    confirmada = data.get('confirmar_reabertura')
    if 'confirmar_reabertura' in data and (not isinstance(confirmada, str) or not re.fullmatch(r'[a-f0-9]{64}', confirmada)):
        raise ValueError('Confirmação da reabertura inválida: envie o token que a prévia devolveu.')
    corpo = {k: v for k, v in _sem_cr(data).items() if k != 'confirmar_reabertura'}
    if isinstance(corpo.get('texto'), str):
        # A conta é feita sobre o que de fato vai ser gravado (o texto e o título deste pedido, o estado de agora): o token da prévia só serve se nada
        # disso mudou desde que a pessoa a viu.
        conta_da_previa = {}
        previa = previa_nova_versao(root, data.get('caso'), data.get('id'), corpo['texto'], corpo.get('titulo'), _reconciliacao=conta_da_previa)
        _recusar_conta_refeita_e_cortada(conta_da_previa, confirmada is not None and confirmada == conta_da_previa.get('token_se_cortada'))
        if previa['precisa_confirmar'] and confirmada != previa['confirmar_reabertura']:
            raise ValueError(f'Reabertura pendente: esta versão apaga a revisão de {previa["revisoes_afetadas"]} afirmação(ões) já revisada(s) '
                             f'(as reabertas e as que saem do texto). Confira a lista e confirme enviando confirmar_reabertura = '
                             f'{previa["confirmar_reabertura"]}. Nada foi gravado.')
    return _salvar(root, corpo, conta)


def vincular(root, data, conta=None):
    """``{…, id, anterior_sha256, afirmacao_id, evidencias}``: substitui os vínculos de uma afirmação."""
    _campos(data, {'id', 'anterior_sha256', 'afirmacao_id', 'evidencias'})
    body = {k: v for k, v in data.items() if k not in ('afirmacao_id', 'evidencias')}
    quem = caderno.autoria(conta, data.get('autor'), 'Autoria humana')
    body['afirmacoes'] = [{'id': data.get('afirmacao_id'), 'evidencias': data.get('evidencias'),
                           'por': {'autor': quem['autor'], **({'conta_id': quem['conta_id']} if 'conta_id' in quem else {})}}]
    return _salvar(root, body, conta)


def revisar(root, data, conta=None):
    """``{…, id, anterior_sha256, afirmacao_id, decisao, observacao_revisao?}`` → revisão humana registrada.

    Só uma conta autenticada da Mesa revisa: sem ``conta`` o pedido é recusado, e o evento
    gravado leva a conta e o horário. Nenhum campo do cliente declara a revisão por conta própria.
    """
    _campos(data, {'id', 'anterior_sha256', 'afirmacao_id', 'decisao', 'observacao_revisao', OPCIONAL_DA_REVISAO})
    account = caderno.conta_valida(conta)
    if account is None:
        raise ValueError('A revisão humana exige uma conta autenticada da Mesa; a IA e o modo local não registram revisão.')
    current = detalhe(root, data.get('caso'), data.get('id'))
    pedido_id = data.get('afirmacao_id')
    if isinstance(pedido_id, str) and not any(a['id'] == pedido_id for a in current['estado']['afirmacoes']):
        _, sem_frase = _pedidos_abertos(current['historico'], current['estado'])
        if not any(p['afirmacao_id'] == pedido_id for p in sem_frase):
            raise ValueError('Afirmação não encontrada nesta versão do texto.')
    # A sequência do evento entra no pedido; numa repetição ela é a do evento já gravado, e o Core
    # devolve o registro (mesmo conteúdo) ou recusa a tentativa reutilizada com outro conteúdo.
    done = next((e['sequencia'] for e in current['historico'] if e['requisicao_id'] == data.get('requisicao_id')), None)
    sequence = done if done is not None else len(current['historico']) + 1
    body = {k: v for k, v in data.items() if k not in ('afirmacao_id', 'decisao', 'observacao_revisao', OPCIONAL_DA_REVISAO)}
    body['revisao'] = {'afirmacao_id': data.get('afirmacao_id'), 'decisao': data.get('decisao'),
                       'observacao': data.get('observacao_revisao', ''), 'conta_id': account['id'],
                       'responsavel': account['nome'], 'sequencia': sequence}
    if OPCIONAL_DA_REVISAO in data:
        if data.get('decisao') not in PEDIDOS:
            raise ValueError('A evidência sugerida só vale quando o editor pede ajuste ou diz que falta suporte.')
        sugerida = ev.referencia(data[OPCIONAL_DA_REVISAO])  # só a referência: papel, suporte e natureza são de quem liga
        ev.resolver(root, data.get('caso'), sugerida)  # e tem de ser da apuração aberta
        body['revisao'][OPCIONAL_DA_REVISAO] = sugerida
    return _salvar(root, body, account)


def _marcar_acao(root, data, conta, campo, pedido):
    """Corpo de uma ação de dossiê sobre uma afirmação: a autoria e a sequência do evento entram no registro (como na revisão)."""
    current = detalhe(root, data.get('caso'), data.get('id'))
    quem = caderno.autoria(conta, data.get('autor'), 'Autoria humana')
    done = next((e['sequencia'] for e in current['historico'] if e['requisicao_id'] == data.get('requisicao_id')), None)
    sequence = done if done is not None else len(current['historico']) + 1
    body = {k: v for k, v in data.items() if k not in ('afirmacao_id', 'tipo', 'atribuicao', 'calculo', 'motivo', 'justificativa')}
    body['afirmacoes'] = [{'id': data.get('afirmacao_id'), 'dossie': {campo: pedido(_marca(quem, sequence))}}]
    return body


def classificar(root, data, conta=None):
    """``{…, id, anterior_sha256, afirmacao_id, tipo, atribuicao?, calculo?}``: o que a frase publicada é (R-DOS-3). ``tipo``:
    fato_documentado, alegacao_atribuida (com ``atribuicao``: quem, onde, identificada_na_materia), inferencia, calculo (com
    ``calculo``: fórmula, operandos, unidade, resultado) ou opiniao. Opinião não precisa de documento, mas precisa estar marcada."""
    _campos(data, {'id', 'anterior_sha256', 'afirmacao_id', 'tipo', 'atribuicao', 'calculo'})
    body = _marcar_acao(root, data, conta, 'enunciado', lambda marca: {
        'tipo': data.get('tipo'), 'atribuicao': data.get('atribuicao'), 'calculo': data.get('calculo'), 'marca': marca})
    return _salvar(root, body, conta)


def justificar(root, data, conta=None):
    """``{…, id, anterior_sha256, afirmacao_id, justificativa}``: a justificativa de uma afirmação sem documento, que libera a versão
    de entrega do dossiê: ``{tipo: fonte_protegida|fato_notorio|opiniao|entrevista_gravada_sob_guarda, motivo}``; ``null`` a retira."""
    _campos(data, {'id', 'anterior_sha256', 'afirmacao_id', 'justificativa'})
    justificativa = data.get('justificativa')
    if justificativa is not None and (not isinstance(justificativa, dict) or set(justificativa) != CAMPOS_PEDIDO_JUSTIFICATIVA):
        raise ValueError('Justificativa: escolha fonte protegida, fato notório, opinião ou entrevista gravada sob guarda, com o motivo.')
    body = _marcar_acao(root, data, conta, 'justificativa', lambda marca: None if justificativa is None else {
        'tipo': justificativa.get('tipo'), 'motivo': justificativa.get('motivo'), 'marca': marca})
    return _salvar(root, body, conta)


def _salvar(root, data, conta):
    return _conferir_revisoes(COLECAO.salvar(root, data, 'atualizar', conta))


def _valores(text):
    """Números, valores e datas do texto como chaves comparáveis, sem conversão de unidade."""
    result = {}
    for mark in comparador.marcas(text):
        if mark['tipo'] == 'data':
            key = ('data', mark['normalizado'])
        elif mark['tipo'] in ('numero', 'valor_monetario', 'percentual'):
            try:
                key = (mark['tipo'], mark['unidade'], Decimal(mark['valor']))
            except InvalidOperation:
                continue
        else:
            continue
        result.setdefault(key, mark)
    return result


def sinais(texto, trechos, *, atribuida=False):
    """Sinais determinísticos de que a afirmação vai além dos trechos de suporte.

    ``atribuida`` indica que algum vínculo de suporte foi classificado como alegação atribuída.
    Sem trecho textual (evidência visual) não há comparação: devolve lista vazia.
    """
    sources = [t for t in trechos if isinstance(t, str) and t.strip()]
    if not sources:
        return []
    found = []
    claim_plain, sources_plain = _sem_acento(texto), [_sem_acento(t) for t in sources]
    source_values = {}
    for source in sources:
        source_values.update(_valores(source))
    for key, mark in _valores(texto).items():
        if key not in source_values:
            found.append({'tipo': 'numero_divergente', 'trecho': mark['bruto'], 'posicao': mark['posicao'],
                          'detalhe': f'“{mark["bruto"]}” não aparece nas evidências de suporte.'})
    for match in _RE_QUANTIFICADOR.finditer(claim_plain):
        if not any(re.search(r'\b' + re.escape(match.group(0)) + r'\b', s) for s in sources_plain):
            word = texto[match.start():match.end()]
            found.append({'tipo': 'quantificador_mais_forte', 'trecho': word, 'posicao': match.start(),
                          'detalhe': f'“{word}” é mais forte que o que as evidências dizem.'})
    causal = _RE_CAUSAL.search(claim_plain)
    if causal and not any(_RE_CAUSAL.search(s) for s in sources_plain):
        found.append({'tipo': 'causalidade_sem_suporte', 'trecho': texto[causal.start():causal.end()],
                      'posicao': causal.start(),
                      'detalhe': 'A afirmação estabelece causa que as evidências de suporte não declaram.'})
    if (atribuida or any(_RE_ATRIBUICAO.search(s) for s in sources_plain)) and not _RE_ATRIBUICAO.search(claim_plain):
        found.append({'tipo': 'certeza_sem_atribuicao', 'trecho': None, 'posicao': None,
                      'detalhe': 'A fonte atribui a informação a alguém; a afirmação a apresenta como certeza.'})
    return found


def _estado_automatico(links, signals):
    support = [x for x in links if x['estado'] == 'conferida' and x['papel'] == 'suporte']
    if not support:
        return 'sem_suporte'
    strong = any(x['suporte'] == 'sustentado' and x['natureza'] in ev.NATUREZAS_DOCUMENTAIS for x in support)
    contradicted = any(x['estado'] == 'conferida' and x['papel'] == 'contradicao' and x['suporte'] == 'sustentado'
                       for x in links)
    return 'suportada' if strong and not signals and not contradicted else 'suporte_parcial'


def conferencia(root, case, identifier):
    """Visão da conferência: cada afirmação com vínculos conferidos, sinais, estado e revisão humana."""
    record = detalhe(root, case, identifier)
    state, history, cache = record['estado'], record['historico'], {}
    claims, counts = [], dict.fromkeys(ESTADOS, 0)
    pedidos, sem_frase = _pedidos_abertos(history, state)
    identificadores = _identificadores(case, _ordem_do_texto(root, case, record['id']), history)
    for claim in state['afirmacoes']:
        links = ev.conferir_vinculos(root, case, claim['evidencias'], cache)
        support = [x for x in links if x['estado'] == 'conferida' and x['papel'] == 'suporte']
        signals = sinais(claim['texto'], [x['evidencia']['trecho'] for x in support],
                         atribuida=any(x['natureza'] == 'alegacao_atribuida' for x in support))
        automatic = _estado_automatico(links, signals)
        review = None
        if claim['revisao_humana']:
            event = history[claim['revisao_humana']['sequencia'] - 1]
            review = {**claim['revisao_humana'], 'em_utc': event['em_utc'], 'origem_autoria': event['origem_autoria']}
        status = 'revisada_por_humano' if review else automatic
        counts[status] += 1
        dossie = claim.get('dossie') or {'enunciado': None, 'justificativa': None}
        claims.append({**{k: v for k, v in claim.items() if k != 'dossie'}, 'evidencias': links,
                       'identificador': identificadores[claim['id']], 'enunciado': _com_hora(dossie['enunciado'], history),
                       'justificativa': _com_hora(dossie['justificativa'], history),
                       'faltam_no_enunciado': [] if dossie['enunciado'] else ['tipo_de_enunciado'], 'sinais': signals, 'estado_automatico': automatic,
                       'estado': status, 'revisao_humana': review, 'pedido_aberto': pedidos.get(claim['id']),
                       'indisponiveis': sum(1 for x in links if x['estado'] != 'conferida')})
    versions = []
    for event in history:
        if not versions or event['estado']['versao'] != versions[-1]['versao']:
            versions.append({'versao': event['estado']['versao'], 'sequencia': event['sequencia'],
                             'autor': event['autor'], 'em_utc': event['em_utc']})
    return {'caso': case, 'id': record['id'], 'sha256': record['sha256'], 'titulo': state['titulo'],
            'texto': state['texto'], 'versao': state['versao'], 'afirmacoes': claims,
            # Pedidos de ajuste cuja frase saiu do texto (retirada ou reescrita sem sucessora): seguem abertos até o editor revisá-los.
            'pedidos_sem_frase': [{**p, 'identificador': identificadores.get(p['afirmacao_id'])} for p in sem_frase],
            'resumo': {'total': len(claims), 'por_estado': counts,
                       'com_sinais': sum(1 for c in claims if c['sinais']),
                       'reabertas': sum(1 for c in claims if c['reaberta']),
                       # A fila "A revisar" do editor e os pedidos de ajuste que esperam o repórter (fluxo do editor).
                       'a_revisar': sum(1 for c in claims if not c['revisao_humana']), 'pedidos_abertos': len(pedidos) + len(sem_frase),
                       'pedidos_sem_frase': len(sem_frase), 'sem_tipo_de_enunciado': sum(1 for c in claims if c['faltam_no_enunciado'])},
            'versoes': versions,
            'aviso': 'Sinais de exagero são regras fixas sobre o texto extraído, para conferência humana; não '
                     'julgam a reportagem. Só uma conta autenticada registra revisão humana; a IA não revisa.'}


ARQUIVO_DA_ORDEM = '_ordem.json'


def _indice_da_ordem(root, case) -> list[str]:
    """Os textos da apuração na ordem em que foram criados, como a criação os anotou (vazio nas apurações de antes do índice)."""
    caminho = COLECAO.pasta(root, case) / ARQUIVO_DA_ORDEM
    try:
        itens = ler_json(caminho) if caminho.is_file() else []
    except (OSError, ValueError):
        return []
    return [i for i in itens if isinstance(i, str) and re.fullmatch(ID_TEXTO, i)] if isinstance(itens, list) else []


def _registrar_ordem(root, case, identifier) -> None:
    """Anota o texto no fim da ordem de criação (uma vez só). O número do texto passa a não depender de ler nem de ordenar nada do disco."""
    pasta = COLECAO.pasta(root, case)
    with ev._trava(pasta, 'ordem dos textos da redação'):
        itens = _indice_da_ordem(root, case)
        if identifier not in itens:
            escrever_json(pasta / ARQUIVO_DA_ORDEM, [*itens, identifier])


def _ordem_do_texto(root, case, identifier) -> int:
    """A posição do texto entre os da apuração (1 = o primeiro criado), para o identificador estável das afirmações.

    A criação anota o texto num índice de ordem (``_ordem.json``): o número vem dali, sem ler nem validar texto nenhum, de modo que um texto
    ilegível continua ocupando o seu lugar e nunca renumera os outros. Os textos de antes do índice vêm primeiro, na ordem do momento gravado
    no primeiro registro, lido **sem validar** o histórico; o legado cujo primeiro registro não se lê **não se numera** (``ValueError``) e conta
    depois dos outros do legado: a data da pasta, que muda a cada evento, nunca decide. O identificador é a promessa do dossiê:
    "AF-<apuração>-<nº>" tem de ser o mesmo em todas as versões e em todas as gerações."""
    pasta = COLECAO.pasta(root, case)
    indice = _indice_da_ordem(root, case)
    chaves = []
    for caminho in sorted(pasta.glob(COLECAO.prefixo + '*')) if pasta.is_dir() else []:
        if not caminho.is_dir() or not re.fullmatch(ID_TEXTO, caminho.name) or caminho.name in indice:
            continue
        momento = None
        primeiros = sorted(caminho.glob('*.json'))
        if primeiros:
            try:
                bruto = ler_json(primeiros[0]).get('em_utc')
                momento = bruto if isinstance(bruto, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T[\d:.+\-Z]+', bruto) else None
            except (OSError, ValueError, AttributeError):
                momento = None
        if momento is None:  # o primeiro registro não se lê: nada estável diz onde ele estava; não se numera
            if caminho.name == identifier:
                raise ValueError('Texto ilegível: sem o primeiro registro não se numeram as afirmações dele.')
            momento = '~'
        chaves.append((momento, caminho.name))
    chaves.sort()
    ordem = [ident for _, ident in chaves] + indice
    return 1 + (ordem.index(identifier) if identifier in ordem else 0)


def _identificadores(case, ordem, history) -> dict:
    """``AF-<apuração>-<nº>`` de cada afirmação do texto, igual em todas as versões: o número nasce na primeira vez em que a afirmação
    aparece e passa à que a reabre (``anterior_id``). Sai do histórico salvo, sem contador guardado. O primeiro texto da apuração não
    leva o número do texto; os seguintes levam (``AF-<apuração>-T2-07``), para os identificadores não se repetirem."""
    numeros, proximo = {}, 1
    for event in history:
        for claim in event['estado']['afirmacoes']:
            if claim['id'] in numeros:
                continue
            herdado = numeros.get(claim.get('anterior_id'))
            if herdado is None:
                herdado, proximo = proximo, proximo + 1
            numeros[claim['id']] = herdado
    prefixo = f'AF-{case}-' if ordem == 1 else f'AF-{case}-T{ordem}-'
    return {identificador: f'{prefixo}{numero:02d}' for identificador, numero in numeros.items()}


def _com_hora(item, history):
    if item is None:
        return None
    return {**item, 'marca': {**item['marca'], 'em_utc': history[item['marca']['sequencia'] - 1]['em_utc']}}


def identificadores_da_apuracao(root, case) -> dict:
    """``{AF-…: id do texto}`` de todas as afirmações dos textos legíveis da apuração, as retiradas e reescritas incluídas (o número
    nunca se reaproveita): para ligar um registro ao identificador estável da afirmação."""
    saida = {}
    for item in listar(root, case):
        if item['divergente'] or not item['historico']:
            continue
        for af in _identificadores(case, _ordem_do_texto(root, case, item['id']), item['historico']).values():
            saida[af] = item['id']
    return saida


def contagens(root, case):
    """``redacao-pendencias``: por apuração, quantas afirmações da versão atual esperam revisão humana e quantas têm pedido de ajuste
    aberto, para a Visão geral do editor ("3 afirmações esperam a sua revisão") e do repórter ("pediu ajuste em 2 afirmações"). Lê só o
    que está salvo: não abre fonte nem conferência, então é barata para a página inicial."""
    textos, divergentes = [], []
    for item in listar(root, case):
        if item['divergente']:
            divergentes.append({'id': item['id'], 'erro': item['erro']})
            continue
        state = item['estado']
        abertos, sem_frase = _pedidos_abertos(item['historico'], state)
        textos.append({'id': item['id'], 'titulo': state['titulo'], 'versao': state['versao'], 'afirmacoes': len(state['afirmacoes']),
                       'a_revisar': sum(1 for c in state['afirmacoes'] if not c['revisao_humana']),
                       'pedidos_abertos': len(abertos) + len(sem_frase), 'pedidos_sem_frase': len(sem_frase),
                       'atualizado_em_utc': state['atualizado_em_utc']})
    return {'caso': case, 'a_revisar': sum(t['a_revisar'] for t in textos), 'pedidos_abertos': sum(t['pedidos_abertos'] for t in textos),
            'pedidos_sem_frase': sum(t['pedidos_sem_frase'] for t in textos), 'textos': textos, 'divergentes': divergentes}


def quadro(root, case):
    """Lista de textos com o resumo de cada conferência, para a entrada da tela."""
    rows, broken = [], []
    for item in listar(root, case):
        if item['divergente']:
            broken.append({'id': item['id'], 'erro': item['erro']})
            continue
        view = conferencia(root, case, item['id'])
        rows.append({**{k: view[k] for k in ('id', 'sha256', 'titulo', 'versao', 'resumo')},
                     'atualizado_em_utc': item['estado']['atualizado_em_utc']})
    return {'caso': case, 'textos': rows, 'total': len(rows), 'divergentes': broken}
