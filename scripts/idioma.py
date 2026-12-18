"""Idioma de um texto, português ('pt') ou inglês ('en'), por regras fixas, sem modelo.

O MESA.md manda responder no idioma da pergunta, e o modelo nem sempre obedece: numa rodada paga de 18/12/2026, de duas
perguntas em inglês na mesma Mesa e na mesma versão, uma saiu toda em português, puxada pelas etapas, pela cobertura e
pelos achados em português, e a outra escreveu dólar como «US$». Por isso o idioma da pergunta é detectado aqui e gravado
na rodada (registro.json, ``idioma_da_pergunta``). Quando a pergunta é em inglês, o fluxo diz o idioma ao modelo em cada
turno de etapa (``LINHA_INGLES``); na síntese, confere o briefing (``conferir_resposta``) e o recusa no máximo uma vez
(fluxo_codex).

A regra conta palavras funcionais (artigos, preposições, pronomes, conjunções, verbos auxiliares) de duas listas
fechadas. Ficam fora das listas as palavras que as duas línguas escrevem igual: "a", "as", "do", "no", "for", "me", "so",
"era", "some", "num". Também não contam:

- o que está entre aspas (retas, curvas ou angulares, duplas ou simples) e as linhas citadas com ">": é citação, no
  idioma do documento. A aspa simples reta só abre fora de uma palavra e só fecha antes de outra, para o apóstrofo do
  inglês ("company's") não virar aspa;
- links, as marcas entre colchetes ([A001@v1], [fonte:...]) e as abreviaturas "e.g." e "i.e.";
- nomes próprios: a palavra com maiúscula fora do começo da frase, e o "de", "da", "do", "dos", "das" ou "e" entre duas
  delas ("Secretaria de Obras e Logística", "Município de São Sintético").

Palavra com acento ou cedilha do português conta para o português. Um texto sem nenhuma letra minúscula é lido em
minúsculas. Um idioma vence com pelo menos um mínimo de palavras e mais que o dobro das do outro; sem vencedor, o
resultado é None, e quem chama não muda nada: a pergunta segue como antes.

Na pergunta, na dúvida, português (R1 da Lince em 8f3c7c87). O jornalista que pergunta em português cola o trecho do
documento em inglês, muitas vezes sem aspas, e as palavras do trecho venciam ("Explique o trecho: the company shall not
be liable..."). A proporção não separa os dois casos: a pergunta em inglês com um termo português ("What did the audit
find about the licitação?") tem a mesma. Separa o português à vista: uma palavra funcional do português fora das citações
e dos nomes, que não seja conector de nome ("de", "da"... aparecem nos termos portugueses das perguntas em inglês, como
"contrato de gestão"), ou uma palavra de pedido: o verbo ("explique", "traduzir") ou o nome ("resumo", "tradução"), que
abrem o pedido sem palavra funcional ("Resumo: the company shall..."). Antes de procurar, saem as formas que o inglês
escreve com uma palavra da lista do português (R1 da Lince em a2eefeaf): endereço e domínio (o "com" de ".com"), "para. 4",
"nos. 14", "per se", "pro se", "sua sponte" e "em dash". Com português à vista, a pergunta que o inglês venceria fica sem
idioma, como antes do ramo do idioma: nenhuma linha de inglês nas etapas, e o MESA.md manda responder no idioma da
pergunta. Ela não vira 'pt' porque o 'pt' liga a conferência do briefing em português, e essa recusaria a resposta que
cita o documento em inglês sem aspas duplas.

Limites conhecidos, nos testes: a regra é lexical. Uma pergunta curta e mista ("Qual o valor do contract signed by the
Secretary?") fica sem idioma; uma pergunta em inglês que traz, fora de aspas e de nome, uma palavra funcional do
português ("What does the word sobre mean in the contract?") também; alemão e holandês podem ser lidos como inglês ("was",
"in" e "an" estão na lista do inglês); um briefing em inglês que traz uma citação longa em português sem aspas pode ser
lido como português se a citação tiver mais que o dobro das palavras funcionais do resto.
"""
from __future__ import annotations

import re

NOMES = {'pt': 'português', 'en': 'inglês'}
MINIMO_PERGUNTA = 2
MINIMO_RESPOSTA = 15

PT = frozenset('''
o os um uma uns umas da das dos na nas nos numa ao aos à às pelo pela pelos pelas
de em para por com sem sobre entre até após desde
e ou mas que porque porém quando como onde se
qual quais quem quanto quanta quantos quantas
ele ela eles elas isso isto este esta estes estas esse essa esses essas aquele aquela aqueles aquelas
seu sua seus suas lhe lhes
é são foi foram ser sido sendo está estão estava estavam esteve estiveram houve há tem têm teve tinha
será seria pode podem deve devem
não mais menos muito muita muitos muitas também já ainda só apenas então
'''.split())
EN = frozenset('''
the of and to in on at by with from into onto about after before between during under over than
that this these those it its is are was were be been being has have had does did not or but an
which what who whom whose when where why how there their they them he she his her we our you your
will would should could can may might must shall any all each every both such also only if then
'''.split())
CONECTORES = frozenset(('de', 'da', 'do', 'dos', 'das', 'e'))
# The words a question in Portuguese asks with, when nothing else in it is Portuguese ("Explique o trecho: ...",
# "Traduzir: ...", "Resumo: ...", "Tradução de: ..."): the verb, in the imperative or the infinitive, and the request's
# noun. None of them is written so in English. Portuguese in sight in the question (da_pergunta).
PEDIDOS_PT = frozenset('''
explique resuma traduza liste mostre indique identifique aponte descreva verifique analise informe diga encontre calcule
confira detalhe comente explica traduz mostra
explicar resumir traduzir listar mostrar indicar identificar apontar descrever verificar analisar informar dizer
encontrar calcular conferir detalhar comentar
resumo tradução trecho significado contexto explicação análise comentário descrição procede confere
'''.split())
# What English writes with a word of the Portuguese list, out before looking for Portuguese in sight (R1 of the Lince on
# a2eefeaf): an address or a domain (the "com" of ".com"), the abbreviations of paragraph and number before a number
# ("para. 4", "nos. 14"), the Latin of the law ("per se", "pro se", "sua sponte") and the "em dash". An address or a
# domain starts only where its run of letters, digits and dots starts, so each run is read once: linear.
_INGLES_COM_PORTUGUES = re.compile(
    r'(?<![\w.+-])[\w.+-]+@[\w.-]+|(?<![\w.-])[\w-]+(?:\.[\w-]+)+|\b(?:paras?|nos)\.\s*\d|\b(?:per|pro)\s+se\b'
    r'|\bsua\s+sponte\b|\bem\s+dash\b', re.I)
_ACENTO = re.compile(r'[ãõçáéíóúâêôà]')
# Quotes first: a straight quote never spans lines (an odd one would swallow the text up to the next); the curly and the
# angular ones open and close with different marks. A single quote stays in its line and its closing mark is never
# followed by a letter, since both closing marks are also the English apostrophe ("company's", "company’s"); the straight
# one opens only outside a word. The inside of a quote or of a mark never crosses another opening sign of its kind, so an
# opening sign without its closing one costs only the stretch up to the next one and the check stays linear. B1 of the
# Lince on 8f3c7c87: crossing them, 200,000 "[" (the delivery's cap) took about 4 minutes, with the whole process
# stopped, since the re never lets go of the GIL. A nested quote of the same kind leaves the outer one.
_ASPAS = re.compile(r'''"[^"\n]*"|“[^”“]*”|«[^»«]*»|(?<!\w)'[^'\n]*'(?!\w)|‘[^’‘\n]*’(?!\w)''')
_FORA = re.compile(r'https?://\S+|www\.\S+|\[[^\]\[\n]*\]|\b(?:e\.g|i\.e)\.', re.I)
_CITADA = re.compile(r'^[ \t]*>.*$', re.M)
_PALAVRA = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
# Between the previous word and this one: a sentence or an item starts here.
_COMECO = re.compile(r'[.!?:;\n()\[\]•*#|—–-]')
_US = re.compile(r'(?<![A-Za-z])US\$')
LINHA_INGLES = ('Idioma da resposta: inglês, o da pergunta. Escreva em inglês os textos desta etapa (relatórios, redação dos '
                'achados, motivos e o briefing, inclusive os títulos das seções); os campos e os valores fixos do JSON '
                '(sustentado, incluido, pendencia...) e os trechos citados dos documentos ficam como estão. Em inglês, '
                'dólar é $ (não US$) e real é R$, com vírgula de milhar e ponto decimal: $12.5 million, R$1,250.00.')


def sem_citacao(texto):
    """``texto`` sem o que não é dele: aspas, linhas citadas, links, marcas entre colchetes, "e.g." e "i.e."."""
    return _CITADA.sub(' ', _FORA.sub(' ', _ASPAS.sub(' ', texto or '')))


def _palavras(texto, sem=None):
    """As palavras de ``texto`` que podem contar, em minúsculas e na ordem: fora das citações e dos nomes. ``sem``: uma
    expressão do que também sai, depois das citações."""
    texto = sem_citacao(texto)
    if sem is not None:
        texto = sem.sub(' ', texto)
    if not any(c.islower() for c in texto):
        texto = texto.lower()
    palavras = [(m.group(0), m.start(), m.end()) for m in _PALAVRA.finditer(texto)]
    maiuscula = [p[0][0].isupper() for p in palavras]
    for i, (palavra, inicio, _) in enumerate(palavras):
        comeco = i == 0 or _COMECO.search(texto, palavras[i - 1][2], inicio) is not None
        if maiuscula[i] and not comeco:
            continue  # a name
        minuscula = palavra.casefold()
        if (minuscula in CONECTORES and not maiuscula[i] and 0 < i < len(palavras) - 1
                and maiuscula[i - 1] and maiuscula[i + 1]):
            continue  # inside a name: "Secretaria de Obras"
        yield minuscula


def contagem(texto):
    """{'pt': n, 'en': n}: as palavras funcionais de cada idioma em ``texto``, pelas regras do módulo."""
    conta = {'pt': 0, 'en': 0}
    for palavra in _palavras(texto):
        if palavra in PT or _ACENTO.search(palavra):
            conta['pt'] += 1
        elif palavra in EN:
            conta['en'] += 1
    return conta


def portugues_a_vista(texto):
    """Se ``texto`` tem, fora das citações e dos nomes, uma palavra funcional do português que não é conector de nome
    ("de", "da"...: aparecem nos termos portugueses das perguntas em inglês) ou uma palavra de pedido ("explique",
    "traduzir", "resumo"). Antes saem as formas que o inglês escreve com palavra da lista do português ("para. 4", "per
    se", um domínio ".com")."""
    return any((palavra in PT and palavra not in CONECTORES) or palavra in PEDIDOS_PT
               for palavra in _palavras(texto, _INGLES_COM_PORTUGUES))


def vencedor(conta, minimo):
    """'pt' ou 'en' quando um idioma tem pelo menos ``minimo`` palavras e mais que o dobro das do outro; senão None."""
    pt, en = conta['pt'], conta['en']
    if pt >= minimo and pt > 2 * en:
        return 'pt'
    if en >= minimo and en > 2 * pt:
        return 'en'
    return None


def da_pergunta(texto):
    """O idioma da pergunta, 'pt' ou 'en', ou None quando não está claro. Na dúvida, português: o inglês que vence com
    português à vista (a pergunta em português com um trecho em inglês sem aspas) deixa a pergunta sem idioma."""
    resultado = vencedor(contagem(texto), MINIMO_PERGUNTA)
    if resultado == 'en' and portugues_a_vista(texto):
        return None
    return resultado


def do_registro(registro):
    """O idioma gravado no registro da rodada, ou None (rodada anterior a ele, registro de outra forma, sem idioma claro)."""
    valor = registro.get('idioma_da_pergunta') if isinstance(registro, dict) else None
    return valor if valor in NOMES else None


def conferir_resposta(texto, pedido):
    """O briefing ``texto`` contra o idioma ``pedido`` da pergunta: {'pedido', 'contagem', 'encontrado', 'problemas',
    'recusas'}. ``problemas``: 'idioma' quando o briefing está claramente no outro idioma; 'moeda' quando, em inglês,
    escreve dólar como «US$» fora das citações. ``recusas`` são as frases para o modelo refazer a síntese."""
    conta = contagem(texto)
    encontrado = vencedor(conta, MINIMO_RESPOSTA)
    problemas, recusas = [], []
    if encontrado and encontrado != pedido:
        problemas.append('idioma')
        recusas.append(f'Idioma da resposta: {NOMES[pedido]}, o da pergunta, mas o briefing está em {NOMES[encontrado]}. '
                       f'Reescreva o briefing inteiro em {NOMES[pedido]}, inclusive os títulos das seções; os trechos '
                       'citados entre aspas ficam no idioma do documento.')
    if pedido == 'en' and _US.search(sem_citacao(texto)):
        problemas.append('moeda')
        recusas.append('Em inglês, escreva dólar com $ (não US$), como em $12.5 million; real continua R$.')
    return {'pedido': pedido, 'contagem': conta, 'encontrado': encontrado, 'problemas': problemas, 'recusas': recusas}


def aviso(resultado):
    """O aviso ao jornalista de um briefing publicado com o problema de ``resultado``, depois de uma recusa."""
    partes = []
    if 'idioma' in resultado['problemas']:
        partes.append(f'A resposta saiu em {NOMES[resultado["encontrado"]]}, mas a pergunta foi feita em '
                      f'{NOMES[resultado["pedido"]]}.')
    if 'moeda' in resultado['problemas']:
        partes.append('A resposta em inglês escreve dólar como US$.')
    return ' '.join(partes + ['A Mesa pediu a correção uma vez e publicou a resposta assim, para a pergunta não ficar sem '
                              'resposta.'])
