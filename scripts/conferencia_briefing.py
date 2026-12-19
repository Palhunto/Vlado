"""Conferência do briefing contra os achados, sem modelo, antes de publicar a síntese (L5 da auditoria editorial).

O briefing só pode dizer o que os achados revisados dizem. Cada frase factual do briefing precisa estar coberta
por um achado revisado, com localizador: a marca ``[A001@v1]`` (ou, na lista "Outros achados sustentados", o
``A001 v1`` por extenso) ou um ``[fonte:REFERENCIA]`` de uma evidência ligada a um achado, na própria frase ou no
mesmo parágrafo ou item de lista. Coberta a frase, ela é comparada, por regras fixas, com a redação desses achados
e com os trechos das evidências deles. A síntese é recusada, com o motivo de cada frase, quando:

- ``afirmacao_sem_achado``: a frase traz número, data ou valor (em qualquer seção, também numa frase negativa) ou
  um quantificador forte, e nenhum achado a cobre; com número, o motivo diz qual achado incluído traz o valor (a marca
  a pôr) ou que nenhum o traz (retirá-lo);
- ``fonte_sem_achado``: o ``[fonte:...]`` é uma leitura da rodada que não sustenta nenhum achado publicado;
- ``fonte_fora_da_forma``: um ``[fonte:`` que não abre marca válida (sem fechar, vazia, cortada por quebra de linha ou
  com mais de 200 caracteres), que não aponta para leitura nenhuma (B1 da Coruja sobre c0cab8ed);
- ``numero_fora_do_achado``: número, data ou valor que não está na redação nem nos trechos dos achados citados
  (o resultado de uma conta escrita por extenso, depois do ``=``, é derivado e não precisa estar);
- ``quantificador_mais_forte``: "tudo", "todos", "integralmente", "sempre"... sem correspondente no achado; o motivo
  mostra a redação dos achados citados (até dois, cada uma até 160 caracteres), para a frase dizer o alcance dela;
- ``ressalva_omitida``: o achado diz que algo é parcial ("parcialmente", "em parte") e nenhuma frase que o cita
  conserva a ressalva. É a falha "o Acórdão X reformou tudo" quando a reforma foi parcial;
- ``desfecho_sem_sujeito`` (R12 da Lupa, MESA.md 1.4.0 ou depois): a síntese declarou ``decisao_colegiada``
  "nao_ha" (o corpus só traz votos, pareceres ou propostas) e uma oração traz um particípio de desfecho (afastado,
  mantido, sanado, condenado e as flexões) sem relator, voto ou propõe na mesma oração. É a falha "os débitos foram
  afastados" quando só o relator propôs afastá-los. Oração aqui é o trecho da frase entre pontos e vírgulas (os
  dois-pontos não separam: "O voto conclui: as multas foram mantidas" tem sujeito); vale em todo o briefing, também
  na lista e nas lacunas, porque o tom é risco jurídico onde quer que esteja. O pedido ou a opinião de uma parte
  (pede, requer, opina, sustenta, alega e recomenda, nas formas comuns) cobre só o particípio da completiva "que ..."
  dele, até um ", e" ou ", mas" que abre outra oração (o "que" depois deles é de outra oração, R1 da Coruja sobre ad45ea0) (N1 da Coruja sobre a9ad523, estreitada pelo B1 dela sobre b9aa30a):
  "a defesa pede que sejam afastados" passa, e "alegaram que [...], e foram afastados" é recusada. Limites conhecidos, nos testes: a oração ligada por "e" a outra que tem
  sujeito passa ("o relator propõe a multa e os débitos foram afastados"); a voz ativa passa ("o Pleno manteve a
  multa", N2 da Coruja), porque a regra olha o particípio; e um fato de pessoal com o mesmo particípio é recusado
  ("o servidor foi afastado do cargo"), porque separá-lo do desfecho exigiria uma regra frágil.

Número sempre precisa de achado, em qualquer seção e também numa frase negativa: "não houve licitação para o
contrato de R$ 5 milhões" afirma o valor do contrato (B2 da Coruja à L5). Só o quantificador forte fica livre numa
frase de limite (não localizado, não se aplica, pendência, insuficiência) e na seção de lacunas e diligências, que
declaram o que falta e não um fato; se citarem um achado, as regras valem igual. Números que já estão na pergunta
e contagens pequenas (inteiros até 10, sem unidade) não contam como fato novo.

Quantificador é só o de fato (todos, tudo, sempre, nunca, nenhum, integralmente...): adjetivos como "inteiro teor"
e "nome completo" não dizem alcance e não entram na lista.

A conferência vale para as rodadas congeladas com os prompts 1.5.0 ou depois, nos dois modos de instrução; uma
rodada legada (até 1.4.1), inclusive a retomada de uma interrompida, segue sem ela (decisão do Maestro, R3).

Causalidade e certeza onde o achado atribui a alguém (as regras da Conferência da redação) ficam como alerta, sem
barrar: o falso positivo ali é comum e travaria a pergunta.

Os limites conhecidos estão nos testes: as regras são lexicais e não leem o sentido. Uma frase de limite pode
carregar um fato junto ("o contrato foi pago, mas o aditivo não foi localizado"); a revisão humana continua.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
import unicodedata

from comum import ABRE_FONTE, marcas_de_fonte
import comparador
import conferencia_redacao

LIMITE_MOTIVOS = 6
# Os da Conferência da redação mais os que faltavam para o texto de síntese ("tudo", "integralmente"...). Só
# quantificadores e advérbios de alcance: um adjetivo solto ("inteiro teor", "nome completo", "valor integral")
# não diz alcance, e recusá-lo travaria a frase certa.
QUANTIFICADORES = tuple(dict.fromkeys(conferencia_redacao._QUANTIFICADORES + (
    'tudo', 'integralmente', 'na integra', 'por inteiro', 'totalidade', 'por completo', 'plenamente',
    'unanimemente', 'por unanimidade', 'all', 'every', 'everything', 'entirely', 'fully', 'totally', 'wholly',
    'always', 'never', 'none', 'nobody', 'completely', 'unanimously')))
_RE_QUANTIFICADOR = re.compile(r'\b(?:' + '|'.join(re.escape(q) for q in sorted(QUANTIFICADORES, key=len, reverse=True)) + r')\b')
_RE_PARCIAL = re.compile(r'\b(?:parcial|parciais|parcialmente|em parte|partial|partially|in part)\b')
_RE_LIMITE = re.compile(
    r'\bnao (?:foi|foram|ha|houve|se aplica|consta|constam|aparece|aparecem|traz|trazem|permite|permitem|'
    r'localiz|encontr|identific|esta|estao)|\b(?:insuficien|pendenc|pendente|lacuna|nao localizad|sem (?:suporte|'
    r'evidencia|achado|registro|documento|fonte))|\bnot (?:found|located|applicable|available|apply)|'
    r'\bno (?:evidence|record|support)\b|\binsufficien|\bpending\b|\bgaps?\b')
_RE_SECAO_LIVRE = re.compile(r'lacuna|diligenc|pendenc|limite|limitac|gaps?\b|follow|next step|limitation')
# At most 9 digits in the ID and in the version, as registros_achados._MARCA (N2 and N3 of the Coruja on 507c8d7): a longer
# number is not a mark (the synthesis refuses it), and int() never reads it (above 4300 digits Python refuses it, in English).
_RE_MARCA = re.compile(r'\[(A[0-9]{3,9})@v([1-9][0-9]{0,8})\]')
# At most 200 characters inside a [fonte:...] mark, as the screen reads it (interface/leitura.js). A reference is a
# sha256 (64 hex). Without the ceiling, a line of unclosed "[fonte:" cost the square of its length in one search,
# holding the interpreter for every thread (Coruja, 12/12: 400 thousand characters, 171.6 s).
_RE_FONTE = re.compile(r'\[fonte:([^\]\n]{1,200})\]')
_RE_POR_EXTENSO = re.compile(r'(?<![\w@\[])(A[0-9]{3,9})[ \t]+v([1-9][0-9]{0,8})(?!\d)')
# A heading, a bold line or a short label ("Outro lado:"), up to five words, on a line of its own.
_RE_TITULO = re.compile(r'^\s*(?:#{1,6}\s+.*|(?:\*\*|__)[^*_\n]+(?:\*\*|__):?|(?:\*\*|__)?[^\W\d][^.!?:\n]{0,48}:(?:\*\*|__)?)\s*$')
_RE_ITEM = re.compile(r'^\s*(?:[-*+]|\d+[.)]|\|)\s*')
_MULTIPLICADORES = (('trilh', 10 ** 12), ('trillion', 10 ** 12), ('bilh', 10 ** 9), ('billion', 10 ** 9),
                    ('milh', 10 ** 6), ('million', 10 ** 6), ('mil', 10 ** 3), ('thousand', 10 ** 3))
# R12: outcome participles and who may be their subject when the corpus has no collegiate decision.
_RE_DESFECHO = re.compile(r'\b(?:afastad|mantid|sanad|condenad)(?:o|a|os|as)\b')
_RE_SUJEITO = re.compile(r'\b(?:relator|relatora|relatores|relatoras|relatoria|voto|votos|propoe|propoem|propos|'
                         r'propor|propondo)\b')
# N1 of the Coruja on a9ad523, narrowed by her B1 on b9aa30a: a party's request or opinion covers only the participle
# inside its own "que ..." clause, up to a ", e" that opens another one.
_RE_PARTE = re.compile(r'\b(?:pede|pedem|pediu|pediram|requer|requerem|requereu|requereram|opina|opinam|opinou|'
                       r'opinaram|sustenta|sustentam|sustentou|sustentaram|alega|alegam|alegou|alegaram|'
                       r'recomenda|recomendam|recomendou|recomendaram)\b')
_RE_QUE = re.compile(r'\bque\b')
# Where another clause starts inside a sentence: the party's "que" must come before it, and the cover ends there.
# Also an "e" without comma that starts a new predicate with an auxiliary ("... e foram afastados"): the rest of the
# R1 of the Coruja on ad45ea0. A participle joined by "e" alone ("que sejam revistos e afastados") stays covered.
_RE_OUTRA_ORACAO = re.compile(r', (?:e|mas)\b| e (?=(?:foi|foram|sao|seria|seriam|sera|serao|ficou|ficaram|'
                              r'teve|tiveram)\b)')
_RE_ORACAO = re.compile(r';')
_DEPOIS = re.compile(r'\s*(trilh\w*|bilh\w*|milh\w*|mil\b|thousand|million|billion|trillion|bi\b|mi\b|tri\b)', re.I)


def _plano(texto):
    return ''.join(c for c in unicodedata.normalize('NFKD', texto) if not unicodedata.combining(c)).casefold()


def _sem_marcas(texto):
    return _RE_POR_EXTENSO.sub(' ', _RE_FONTE.sub(' ', _RE_MARCA.sub(' ', texto)))


def _multiplicador(mark, texto):
    unidade = _plano(mark.get('unidade') or '')
    for nome, fator in _MULTIPLICADORES:
        if nome in unidade:
            return fator
    seguinte = _DEPOIS.match(texto, mark['posicao'] + len(mark['bruto']))
    if seguinte:
        palavra = _plano(seguinte.group(1))
        return next((f for n, f in _MULTIPLICADORES if palavra.startswith(n)),
                    {'bi': 10 ** 9, 'mi': 10 ** 6, 'tri': 10 ** 12}.get(palavra, 1))
    return 1


def _chave(mark, texto):
    """A chave comparável de uma marca do comparador em ``texto`` (a de valores), ou None quando ela não é número, data
    nem valor."""
    if mark['tipo'] == 'data':
        return ('data', mark['normalizado'])
    if mark['tipo'] in ('numero', 'valor_monetario', 'percentual'):
        try:
            valor = Decimal(mark['valor']) * _multiplicador(mark, texto)
        except (InvalidOperation, TypeError):
            return None
        return ('pct' if mark['tipo'] == 'percentual' else 'qtd', valor.normalize())
    return None


def valores(texto, idioma=None):
    """[(chave, bruto, posição)] dos números, datas e valores, comparáveis entre formatos ("8,75 milhões" e
    "8.750.000,00" têm a mesma chave; "2024" casa com qualquer data de 2024). ``idioma`` 'en': números e datas pela
    convenção do inglês (comparador.marcas)."""
    return [(chave, mark['bruto'], mark['posicao']) for mark in comparador.marcas(texto, idioma)
            if (chave := _chave(mark, texto)) is not None]


# A prevenção das recusas (18/12/2026, 4a e 4b do plano aprovado pelo Maestro): os valores de um achado que o briefing pode
# citar, como estão escritos. Vão nos dados da síntese (fluxo_codex, numeros_por_achado, até CITAVEIS_POR_ACHADO por achado)
# e na recusa do número fora do achado (os da mesma espécie, até CITAVEIS_NA_RECUSA).
CITAVEIS_POR_ACHADO = 12
CITAVEIS_NA_RECUSA = 6
# N1 da Tranca na prevenção: o valor citável não tinha teto de tamanho («R$» seguido de 5 mil algarismos saía inteiro, 5.006
# caracteres, até 12 por achado nos dados da síntese e 6 na recusa). Um valor mais longo que isto não é oferecido: cortado,
# seria outro valor para o modelo copiar. Os de verdade cabem com folga («US$ 1,234,567,890.50 million» tem 28 caracteres,
# «12 de setembro de 2025» tem 22); os 60, e não os 40 que a Tranca sugeriu, deixam lugar a uma unidade por extenso.
CARACTERES_POR_VALOR = 60


def _citavel(mark):
    """Valor em moeda, percentual, data e número com unidade. O número solto fica de fora: o comparador lê como número um
    pedaço de CPF, CNPJ, processo, artigo ou folha («CPF 123.456.789-09» dá 123.456.789 e 09)."""
    return mark['tipo'] in ('valor_monetario', 'percentual', 'data') or (mark['tipo'] == 'numero' and bool(mark.get('unidade')))


def _escrito(mark, texto):
    """O valor como ``texto`` o escreve, com a palavra de escala que vem depois dele quando a chave a usa: o comparador
    deixa "million" fora de "$12.5 million" (o "milhões" de "R$ 8,75 milhões" já fica dentro)."""
    unidade = _plano(mark.get('unidade') or '')
    if mark['tipo'] != 'data' and not any(nome in unidade for nome, _ in _MULTIPLICADORES):
        seguinte = _DEPOIS.match(texto, mark['posicao'] + len(mark['bruto']))
        if seguinte and _multiplicador(mark, texto) != 1:
            return texto[mark['posicao']:seguinte.end()]
    return mark['bruto']


def _leitura_inteira(texto, idioma):
    """As marcas de ``texto`` lidas nas duas convenções, sem sobreposição: em cada posição, a citável, depois a de
    grafia mais longa e, no empate, a da rodada. Um valor escrito na outra convenção sai inteiro: numa rodada em português,
    a leitura da rodada corta "US$ 1,234,567.50" em "US$ 1,234" e não lê "8/28/2022" como data. Copiada, a grafia inteira
    passa na conferência, que lê o briefing e o trecho do mesmo jeito."""
    candidatas = []
    for ordem, convencao in enumerate((idioma, None if idioma == 'en' else 'en')):
        for mark in comparador.marcas(texto, convencao):
            candidatas.append(((mark['posicao'], not _citavel(mark), -len(mark['bruto']), ordem), mark))
    escolhidas, fim = [], -1
    for _, mark in sorted(candidatas, key=lambda c: c[0]):
        if mark['posicao'] >= fim:
            escolhidas.append(mark)
            fim = mark['posicao'] + len(mark['bruto'])
    return escolhidas


def _citaveis_do_texto(texto, idioma, memoria=None):
    """[(chave, escrito)] de cada valor citável de ``texto``, na ordem, como está escrito (com repetição). ``memoria``: o
    dicionário de uma chamada de ``conferir``, por (texto, idioma); o texto é o mesmo, a leitura também."""
    if memoria is not None and (texto, idioma) in memoria:
        return memoria[(texto, idioma)]
    lidos = []
    for mark in _leitura_inteira(texto, idioma):
        chave = _chave(mark, texto) if _citavel(mark) else None
        escrito = _escrito(mark, texto) if chave is not None else ''
        if chave is not None and len(escrito) <= CARACTERES_POR_VALOR:
            lidos.append((chave, escrito))
    if memoria is not None:
        memoria[(texto, idioma)] = lidos
    return lidos


def citaveis(textos, idioma=None, limite=CITAVEIS_POR_ACHADO, especie=None, memoria=None):
    """[(chave, escrito)] dos valores de ``textos`` (a redação de um achado e os trechos das evidências dele) que o
    briefing pode citar, na ordem do texto, sem repetir a chave, até ``limite``, como estão escritos (_leitura_inteira).
    ``especie`` ('data', 'pct' ou 'qtd') fica só com a espécie de uma chave. ``memoria``: a de ``conferir`` (R2 da Tranca na
    prevenção: a recusa 4b relia os mesmos textos a cada número fora, por papel, e triplicava o tempo da conferência)."""
    vistos = {}
    for texto in textos:
        for chave, escrito in _citaveis_do_texto(texto or '', idioma, memoria):
            if (especie and chave[0] != especie) or chave in vistos:
                continue
            vistos[chave] = escrito
            if len(vistos) == limite:
                return list(vistos.items())
    return list(vistos.items())


def _conhecidos(texto, idioma=None):
    """As chaves de um texto de origem: a pergunta, a redação de um achado, o trecho de uma evidência. Na rodada em inglês,
    pelas duas leituras: o documento tem a convenção dele, e o achado pode ter vindo na do documento. Só o briefing, o
    texto conferido, é lido numa convenção só."""
    chaves = {k for k, _, _ in valores(texto)}
    if idioma == 'en':
        chaves |= {k for k, _, _ in valores(texto, 'en')}
    return chaves


def _coberto(chave, conhecidas):
    if chave in conhecidas:
        return True
    kind, valor = chave
    datas = [v for k, v in conhecidas if k == 'data']
    if kind == 'data':  # "março de 2025" diante de "2025-03-03"
        return any(d.startswith(valor) for d in datas)
    if kind == 'qtd' and valor == valor.to_integral_value() and 1000 <= valor <= 2999:
        return any(d.startswith(str(int(valor))) for d in datas)  # o ano de uma data citada
    return False


def _por_valor(conjuntos):
    """R1 da Lince sobre a V (18/12/2026): o índice de ``conjuntos`` ({achado: chaves}) para ``_cobrem``, feito uma vez. A
    recusa do número sem marca lia as chaves de cada achado incluído para cada frase sem marca: num briefing hostil (200 mil
    caracteres, 40 achados), de 0,6 s antes da V a 9 ou 10 s com ela."""
    exatos, datas = {}, {}
    for achado, conjunto in conjuntos.items():
        for chave in conjunto:
            exatos.setdefault(chave, set()).add(achado)
            if chave[0] == 'data':
                for fim in range(1, len(chave[1]) + 1):
                    datas.setdefault(chave[1][:fim], set()).add(achado)
    return exatos, datas


def _cobrem(chave, indice):
    """Os achados de ``indice`` (_por_valor) cujas chaves cobrem ``chave``, pela regra de _coberto: o mesmo valor, a data
    que começa por ele ("março de 2025" diante de "2025-03-03") ou, para o número de 1000 a 2999 inteiro, o ano de uma
    data citada."""
    exatos, datas = indice
    kind, valor = chave
    com = exatos.get(chave, set())
    if kind == 'data':
        return com | datas.get(valor, set())
    if kind == 'qtd' and valor == valor.to_integral_value() and 1000 <= valor <= 2999:
        return com | datas.get(str(int(valor)), set())
    return com


def _contagem_pequena(chave, bruto):
    kind, valor = chave
    return kind == 'qtd' and re.fullmatch(r'\d{1,2}', bruto.strip()) is not None and valor <= 10


def _blocos(texto):
    """Parágrafos, itens de lista e linhas de tabela, cada um com o título da seção em que está."""
    blocos, atual, titulo = [], [], ''

    def fechar():
        if atual:
            blocos.append((titulo, '\n'.join(atual)))
            atual.clear()
    for linha in texto.splitlines():
        if not linha.strip():
            fechar()
        elif (_RE_TITULO.match(linha) and len(linha.split()) <= 6 and not _RE_MARCA.search(linha)
              and ABRE_FONTE not in linha):
            fechar()
            titulo = linha.strip().strip('#*_: ')
        elif _RE_ITEM.match(linha):
            fechar()
            atual.append(linha)
            fechar()
        else:
            atual.append(linha)
    fechar()
    return blocos


def _citacoes(texto, lista):
    marcas = {(a, int(v)) for a, v in _RE_MARCA.findall(texto)}
    if lista:
        marcas |= {(a, int(v)) for a, v in _RE_POR_EXTENSO.findall(texto)}
    validas, fora_da_forma = marcas_de_fonte(texto)
    return marcas, set(validas), fora_da_forma


def _resumo(frase, trocar=None, nomes=()):
    """``frase`` in one line, up to 160 characters. The Tranca's note (Leva 2, 18/12/2026): cut at 157, a document's name
    could be cut in the middle, and the swap of what the screen reads (fonte_protegida.ocultar) does not find the half
    of a name. ``trocar``, the protected-source swap of the case, goes over the text joined in one line, before the cut:
    a protected name goes as its label. ``nomes``: the names of the case's documents (fonte_protegida.nomes_dos_documentos,
    spaces joined): the cut never splits one, and goes before it, so that the swap of a document protected later finds
    it whole in what was kept."""
    # Joined BEFORE the swap (N1 of the Tranca on 9388de81): a name written with a line break, a tab or two spaces is whole only once joined.
    frase = ' '.join(frase.split())
    frase = trocar(frase) if trocar is not None else frase
    if len(frase) <= 160:
        return frase
    corte, antes = 157, None
    while corte != antes:  # a name that ends past the cut sends it to where the name begins; another may begin before that
        antes = corte
        for nome in nomes:
            inicio = frase.find(nome, max(0, corte - len(nome) + 1), corte + len(nome) - 1)
            if inicio != -1:
                corte = min(corte, inicio)
    return frase[:corte] + '...'


def aplica(instrucoes):
    """A conferência vale para rodadas congeladas com os prompts 1.5.0 ou depois (R3); a legada segue sem ela."""
    try:
        versao = tuple(int(x) for x in str((instrucoes or {}).get('versao_prompts') or '').split('.'))
    except ValueError:
        return False
    return len(versao) == 3 and versao >= (1, 5, 0)


def desfechos_sem_sujeito(frase):
    """R12: the outcome participles of ``frase`` in a clause without relator, voto or propõe, and outside the
    "que ..." clause of a party's request or opinion (up to a ", e")."""
    achados = []
    for oracao in _RE_ORACAO.split(_plano(_sem_marcas(frase))):
        if _RE_SUJEITO.search(oracao):
            continue
        cobertos = []
        for verbo in _RE_PARTE.finditer(oracao):
            # R1 of the Coruja on ad45ea0: a relative "que" after ", e" or ", mas" belongs to another clause.
            corte = _RE_OUTRA_ORACAO.search(oracao, verbo.end())
            limite = corte.start() if corte else len(oracao)
            que = _RE_QUE.search(oracao, verbo.end(), limite)
            if que:
                fim = _RE_OUTRA_ORACAO.search(oracao, que.end())
                cobertos.append((que.end(), fim.start() if fim else len(oracao)))
        achados += [m.group(0) for m in _RE_DESFECHO.finditer(oracao)
                    if not any(inicio <= m.start() < fim for inicio, fim in cobertos)]
    return achados


def conferir(texto, data, evidence_refs, pergunta='', decisao_colegiada=None, idioma=None, trocar=None,
             nomes_dos_documentos=()):
    """{'recusas': [...], 'alertas': [...]} do briefing ``texto`` contra os achados de ``data`` (a revisão que a
    síntese vai publicar, já com os destinos); ``evidence_refs`` liga cada E-ID à referência que o modelo cita.
    ``decisao_colegiada`` é o que a síntese declarou (MESA.md 1.4.0 ou depois; None antes): com "nao_ha", vale a R12.
    ``idioma``: o da pergunta, gravado na rodada (idioma.py). Com 'en', o número e a data do briefing são lidos pela
    convenção do inglês, e os da pergunta, dos achados e dos trechos pelas duas (_conhecidos); com 'pt' ou None, como
    sempre. ``trocar`` e ``nomes_dos_documentos``: a troca da fonte protegida da apuração e os nomes dos documentos dela
    (com os rótulos que a troca põe), para o resumo de cada frase e redação citada (_resumo): sem eles, como antes."""
    from registros_achados import secao_fora_do_briefing
    inteiros = tuple(dict.fromkeys(' '.join(n.split()) for n in nomes_dos_documentos if isinstance(n, str) and n.strip()))

    def resumo(frase):  # ``inteiros``, never ``nomes``: below, ``nomes`` is the findings a refusal names
        return _resumo(frase, trocar, inteiros)
    versoes = {(c['id'], v['versao']): v for c in data['achados'] for v in c['versoes']}
    atuais = {c['id']: c['versoes'][-1]['versao'] for c in data['achados']}
    evidencias = {e['id']: e for e in data['evidencias']}
    por_referencia = {}
    for v in data['vinculos']:
        if atuais.get(v['achado_id']) == v['versao']:
            por_referencia.setdefault(evidence_refs.get(v['evidencia_id']), set()).add((v['achado_id'], v['versao']))

    def trechos(chave, papeis=None):
        result = []
        for v in data['vinculos']:
            if (v['achado_id'], v['versao']) == chave and (papeis is None or v['papel'] in papeis):
                e = evidencias.get(v['evidencia_id']) or {}
                result += [e.get('trecho') or '', (e.get('localizador') or {}).get('descricao') or '']
        return [t for t in result if t]

    # A of the prevention of the refusals: a number in a sentence with no finding's mark hears which included finding
    # has it (its mark is the fix), or that none has (remove it). The keys of each finding are read once, on demand.
    destinos = data.get('destinos')
    incluidos = (sorted(atuais.items()) if destinos is None else
                 sorted((d['achado_id'], d['versao']) for d in destinos if d.get('destino') == 'incluido'))
    chaves_do_achado = {}
    # R2 da Tranca na prevenção (18/12/2026): a leitura de cada texto (redação, trecho) uma vez por conferência, por (texto,
    # idioma). A recusa 4b relia os trechos dos achados citados a cada número fora, por papel: num briefing hostil com marca,
    # 20 mil caracteres iam de 8,2 s a 25,5 s. As chaves de cada texto (_conhecidos) também: cada frase com marca lia de novo
    # os trechos dos achados dela, e a forma plana de cada um (_plano) para o quantificador.
    leituras, conhecidos_de, planos = {}, {}, {}

    def plano_de(t):
        if t not in planos:
            planos[t] = _plano(t)
        return planos[t]

    def conhecidos(t):
        if t not in conhecidos_de:
            conhecidos_de[t] = _conhecidos(t, idioma)
        return conhecidos_de[t]

    def chaves(chave, do_achado=False):
        """The keys of a finding: of its redação and all its passages; ``do_achado``, of the redação and the support
        passages only (R1 of the Agulha: a passage of contradição or contexto does not hold the finding's value)."""
        if (chave, do_achado) not in chaves_do_achado:
            textos = [versoes[chave]['redacao']] + trechos(chave, ('suporte',) if do_achado else None)
            chaves_do_achado[(chave, do_achado)] = set().union(*(conhecidos(t) for t in textos))
        return chaves_do_achado[(chave, do_achado)]

    por_valor = {}

    def achados_com(chave, do_achado=False):
        """Os achados incluídos, na ordem, que têm o valor ``chave`` (R1 da Lince: pelo índice, feito na primeira vez)."""
        if do_achado not in por_valor:
            por_valor[do_achado] = _por_valor({k: chaves(k, do_achado) for k in incluidos if k in versoes})
        com = _cobrem(chave, por_valor[do_achado])
        return [k for k in incluidos if k in com]

    da_pergunta = _conhecidos(pergunta or '', idioma)
    recusas, alertas, citadas_com_ressalva, frases_por_achado = [], [], set(), {}
    principal, lista = secao_fora_do_briefing(texto)
    partes = [(False, b) for b in _blocos(principal)] + [(True, b) for b in _blocos(lista or '')]
    for na_lista, (titulo, bloco) in partes:
        marcas, fontes, fora_da_forma = _citacoes(bloco, na_lista)
        if fora_da_forma:
            recusas.append({'tipo': 'fonte_fora_da_forma', 'frase': resumo(bloco),
                            'motivo': 'Marca [fonte:...] fora da forma (sem fechar, vazia, cortada por quebra de linha ou com '
                                      'mais de 200 caracteres): escreva [fonte:REFERENCIA] com a referência de uma evidência '
                                      'de achado revisado, ou retire a marca.'})
        for ref in sorted(fontes - set(por_referencia)):
            recusas.append({'tipo': 'fonte_sem_achado', 'frase': resumo(bloco),
                            'motivo': f'[fonte:{ref[:16]}...] não sustenta nenhum achado revisado desta rodada; a '
                                      'síntese não acrescenta fatos novos: cite o achado ou retire a frase.'})
        achados = {k for k in marcas if k in versoes}
        for ref in fontes:
            achados |= por_referencia.get(ref, set())
        livre = bool(_RE_SECAO_LIVRE.search(_plano(titulo)))
        for item in conferencia_redacao.dividir(bloco):
            frase = item['texto']
            limpa = _sem_marcas(frase)
            plano = _plano(limpa)
            numeros = [(k, b, p) for k, b, p in valores(limpa, idioma)
                       if k not in da_pergunta and not _contagem_pequena(k, b)]
            fortes = [m.group(0) for m in _RE_QUANTIFICADOR.finditer(plano)]
            if _RE_PARCIAL.search(plano):
                citadas_com_ressalva |= achados
            if decisao_colegiada == 'nao_ha':
                for palavra in dict.fromkeys(desfechos_sem_sujeito(frase)):
                    recusas.append({'tipo': 'desfecho_sem_sujeito', 'frase': resumo(frase),
                                    'motivo': f'"{palavra}" sem sujeito: a síntese declarou que o corpus não traz a '
                                              'decisão do colegiado (decisao_colegiada "nao_ha"), só votos, pareceres '
                                              'ou propostas. Diga na mesma oração quem propõe ou conclui ("o relator '
                                              'propõe afastar", "o voto conclui"), sem apresentar o voto como decisão.'})
            for chave in achados:
                frases_por_achado.setdefault(chave, []).append(frase)
            if not achados:
                # A number is always a fact (B2): also in a negative sentence and in the gaps section.
                forte_livre = livre or _RE_LIMITE.search(plano)
                if numeros:
                    todos = achados_com(numeros[0][0])
                    # R1 of the Agulha: the findings whose redação or support has the value come first; a value only in a
                    # passage of contradição or contexto is named as such, so the mark does not present it as the finding's.
                    proprios = [k for k in todos if k in achados_com(numeros[0][0], do_achado=True)]
                    onde = (proprios or todos)[:3]
                    marca = f'[{onde[0][0]}@v{onde[0][1]}]' if onde else ''
                    lista = ', '.join(f'{a} v{v}' for a, v in onde)
                    um = len(onde) == 1
                    # B1 of the Lince on V (18/12/2026): the same value does not make the finding the support of the
                    # sentence (the date of a contract's signature is not the date of a removal), and "ponha [A001@v1]"
                    # made the sentence pass. The mark comes under her condition; otherwise, the sentence goes.
                    if proprios:
                        lugar = f'o valor está em {lista}: se a frase diz o que {"esse achado" if um else "um desses achados"} diz'
                    else:
                        lugar = (f'o valor só aparece em trecho de contradição ou de contexto de {lista} (não é o valor '
                                 f'{"do achado" if um else "dos achados"}): se a frase diz o que '
                                 f'{"esse trecho" if um else "um desses trechos"} diz')
                    ponha = marca if um else f'a marca {"dele" if proprios else "do achado dele"} (como {marca})'
                    recusas.append({'tipo': 'afirmacao_sem_achado', 'frase': resumo(frase),
                                    'motivo': f'a frase afirma "{numeros[0][1]}" sem achado revisado'
                                              + (f'; {lugar}, ponha {ponha} na frase ou no parágrafo'
                                                 + ('' if proprios else ' e diga de quem é o valor')
                                                 + '; senão, retire a frase (número precisa de achado mesmo numa frase '
                                                   'negativa ou de lacuna).' if onde else
                                                 ', e nenhum achado incluído traz esse valor: retire-o (número precisa de '
                                                 'achado mesmo numa frase negativa ou de lacuna; cite a lei pelo nome, '
                                                 'sem número).')})
                elif fortes and not forte_livre:
                    recusas.append({'tipo': 'afirmacao_sem_achado', 'frase': resumo(frase),
                                    'motivo': f'a frase afirma "{fortes[0]}" sem achado revisado: ponha na frase ou no '
                                              'parágrafo a marca [A…@v…] do achado incluído que a sustenta, ou retire a frase.'})
                continue
            redacoes = [versoes[k]['redacao'] for k in achados]
            conhecidas_texto = redacoes + [t for k in achados for t in trechos(k)]
            conhecidas = set().union(*(conhecidos(t) for t in conhecidas_texto))
            igual = limpa.find('=')
            nomes = ', '.join(f'{a} v{v}' for a, v in sorted(achados))
            for chave, bruto, posicao in numeros:
                if igual != -1 and posicao > igual:
                    continue  # resultado de conta escrita por extenso
                if not _coberto(chave, conhecidas):
                    # 4b: the values of the same kind the cited findings have, as written (documents' and published
                    # findings' text, never the model's new one), finding by finding in order (``achados`` is a set: its
                    # order changes between processes): the second refusal in a row was the costly one.
                    # R1 of the Agulha: by role. The redação and the support passages hold the finding's value; a value
                    # only in a passage of contradição or contexto is listed apart, as not the finding's. At most
                    # CITAVEIS_NA_RECUSA in all, the finding's first; a value in two groups stays in the first.
                    tem, vistos = [], set()
                    nao_e = f'(não é o valor {"do achado" if len(achados) == 1 else "dos achados"})'
                    for papel, rotulo in (('suporte', f'{nomes} {"traz" if len(achados) == 1 else "trazem"}'),
                                          ('contradicao', f'Em trecho de contradição {nao_e}'),
                                          ('contexto', f'Em trecho de contexto {nao_e}')):
                        textos = [t for k in sorted(achados)
                                  for t in ([versoes[k]['redacao']] if papel == 'suporte' else []) + trechos(k, (papel,))]
                        escritos = []
                        for c, escrito in citaveis(textos, idioma, CITAVEIS_NA_RECUSA, chave[0], leituras):
                            if c not in vistos and len(vistos) < CITAVEIS_NA_RECUSA:
                                vistos.add(c)
                                escritos.append(escrito)
                        if escritos:
                            tem.append(f' {rotulo}: {"; ".join(escritos)}.')
                    recusas.append({'tipo': 'numero_fora_do_achado', 'frase': resumo(frase),
                                    'motivo': f'"{bruto}" não está na redação nem nos trechos de {nomes}. Use o valor '
                                              'como o achado o registra; um valor recalculado vem com a conta '
                                              '(operandos = resultado).' + ''.join(tem)})
            suporte = [plano_de(t) for t in redacoes + [t for k in achados for t in trechos(k, ('suporte',))]]
            for forte in dict.fromkeys(fortes):
                if not any(re.search(r'\b' + re.escape(forte) + r'\b', s) for s in suporte):
                    parcial = [f'{a} v{v}' for a, v in sorted(achados) if _RE_PARCIAL.search(_plano(versoes[(a, v)]['redacao']))]
                    # Q2: what the finding says, published text and never the model's new one: "the scope of the
                    # finding" alone made the model guess it.
                    dizem = ' '.join(f'{a} v{v} diz: "{resumo(versoes[(a, v)]["redacao"])}".' for a, v in sorted(achados)[:2])
                    recusas.append({'tipo': 'quantificador_mais_forte', 'frase': resumo(frase),
                                    'motivo': f'"{forte}" é mais forte que {nomes}'
                                              + (f', que registra alcance parcial ({", ".join(parcial)})' if parcial else '')
                                              + '. Escreva no alcance do achado. ' + dizem})
            atribuida = any(versoes[k]['natureza'] == 'alegacao_atribuida' for k in achados)
            for sinal in conferencia_redacao.sinais(limpa, [t for k in achados for t in trechos(k, ('suporte',))],
                                                    atribuida=atribuida):
                if sinal['tipo'] in ('causalidade_sem_suporte', 'certeza_sem_atribuicao'):
                    alertas.append({'tipo': sinal['tipo'], 'frase': resumo(frase), 'achados': sorted(achados),
                                    'motivo': sinal['detalhe']})
    for chave, frases in sorted(frases_por_achado.items()):
        redacao = _plano(versoes[chave]['redacao'])
        if _RE_PARCIAL.search(redacao) and chave not in citadas_com_ressalva:
            recusas.append({'tipo': 'ressalva_omitida', 'frase': resumo(frases[0]),
                            'motivo': f'{chave[0]} v{chave[1]} registra alcance parcial '
                                      f'("{_RE_PARCIAL.search(redacao).group(0)}"), e nenhuma frase que o cita '
                                      'conserva a ressalva. Diga o que foi parcial, como o achado diz.'})
    return {'recusas': recusas, 'alertas': alertas}


def mensagem(resultado, limite=LIMITE_MOTIVOS):
    """Texto da recusa para o modelo refazer a etapa: um motivo por frase, até ``limite`` frases (LIMITE_MOTIVOS), o resto
    contado. A recusa da síntese pede menos frases quando não cabe no corte do erro da ferramenta."""
    recusas = resultado['recusas']
    linhas = [f'{n}) "{r["frase"]}": {r["motivo"]}' for n, r in enumerate(recusas[:limite], 1)]
    if len(recusas) > limite:
        linhas.append(f'... e mais {len(recusas) - limite} frase(s) com o mesmo problema.')
    return ('Conferência do briefing contra os achados (regras fixas, sem modelo): o briefing diz o que os achados '
            'revisados não dizem. Refaça a síntese só com o que os achados sustentam. ' + ' '.join(linhas))
