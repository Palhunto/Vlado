"""Leitura de um CSV para a cópia de trabalho localizada por célula (tarefa csv-teto, item 2, 18/12).

Antes, o CSV entrava só como texto: o índice não o lia (formato sem adaptador) e a ação texto devolvia linhas inteiras de
centenas de colunas, sem dizer de que coluna era cada valor. Agora ele ganha, como o XLSX, uma cópia de trabalho com uma linha
por célula não vazia, ``[L0180 C014 (nome_da_coluna)] valor``, que o índice lê (``markdown_csv_v1``) e a busca acha pelo nome
da coluna ou pelo valor.

- L é o registro do CSV contando o cabeçalho como L1. Coincide com a linha do arquivo quando nenhum valor tem quebra de linha
  dentro de aspas; com quebra, o registro segue contando registros, e o aviso do cabeçalho da cópia diz isso.
- C é a coluna (C001 é a primeira), e o nome entre parênteses é o do cabeçalho, com os espaços e quebras reduzidos a um espaço.
  Coluna além do cabeçalho vai sem nome.
- Os valores vão como gravados, sem conversão de número, data ou moeda; a quebra de linha dentro de um valor vira « ⏎ ».
- A primeira linha é sempre tomada como cabeçalho: não há como saber com certeza se é, e a cópia diz isso.
- Tetos: os do XLSX (LIMITE_CELULAS células preenchidas; LIMITE_DESCOMPACTADO_MEMBRO bytes, o de uma aba do XLSX).
- UTF-8 (com ou sem BOM); se não for UTF-8 válido, Windows-1252 (cp1252, que cobre o Latin-1 imprimível: os dados abertos
  brasileiros vêm assim, separados por «;»), com a codificação no derivado e no resultado (``codificacao``) e um aviso «lido
  como Windows-1252». Nenhuma das duas (um byte que o cp1252 não define), byte nulo, aspas sem fecho ou campo maior que o
  limite do módulo csv recusam a extração (``Recusa``): o original fica preservado e a extração pendente, como hoje.
- TSV (.tsv e .tab) pelo mesmo caminho, com o delimitador tabulação, sem detecção.
"""
import csv
import io
from pathlib import Path

from extrair_office import LIMITE_CELULAS, LIMITE_DESCOMPACTADO_MEMBRO, Recusa

VERSAO_EXTRATOR_CSV = '1'
DELIMITADORES = ',;\t|'
TABULADOS = ('.tsv', '.tab')  # tab-separated: the delimiter is the tab, not detected
TABULARES = ('.csv',) + TABULADOS
# On a tie (as many commas as semicolons in every sampled line: a decimal comma in each row, or one in the header), the
# Sniffer takes the first of this list; its default starts with the comma and read a «;» table as comma-separated, cells
# wrong and «extraído» (R1 of the Coruja on e146f04e). Brazilian open data is «;» with a decimal comma.
PREFERIDOS = [';', '\t', '|', ',']
AMOSTRA = 64 * 1024
LIMITE_NOME_COLUNA = 120
# R7 of the Coruja on e146f04e, Maestro's decision: one index unit per register made every question's round re-index
# 200 thousand units for a 200-thousand-register CSV (26.6 s, a 111 MB .sqlite, a 38 MB index manifest). Up to
# REGISTROS_SEPARADOS registers, one section per register, as before; above it, one section per block of whole
# registers with up to LINHAS_POR_BLOCO cell lines ('## D005 - linhas 20001-20040'), each line keeping its own locator,
# so a citation is by line as before. Only the absurd is refused: above LIMITE_REGISTROS the extraction stays pending.
# Block of lines, not of registers (barra da Coruja on 06f81313): 40 lines is the index passage, so «ler» sends one
# passage and every line it sends can be cited with the reference read; 40 wide registers made a «ler» of 10 to 21
# thousand characters with only 40 citable lines. A register longer than 40 lines stays alone in its block.
REGISTROS_SEPARADOS = 20_000
LINHAS_POR_BLOCO = 40
LIMITE_REGISTROS = 2_000_000


def _nome_coluna(texto: str) -> str:
    nome = ' '.join(texto.split()).replace('[', '(').replace(']', ')')
    return nome if len(nome) <= LIMITE_NOME_COLUNA else nome[:LIMITE_NOME_COLUNA - 1] + '…'


def _valor(texto: str) -> str:
    # splitlines covers every separator the index splits on, as in the XLSX copy.
    return ' ⏎ '.join(texto.splitlines()) if texto else texto


def localizador(registro: int, coluna: int, nome: str = '') -> str:
    base = f'L{registro:04d} C{coluna:03d}'
    return f'{base} ({nome})' if nome else base


def decodificar(dados: bytes, *, tabular: bool = True):
    """(text, encoding) of a file's bytes, the same for the cadastro (``ler_csv``) and the texto action, so that both accept
    and refuse the same bytes (B1 of the Coruja on e146f04e). A null byte is refused before decoding, whatever the encoding
    (UTF-16, a binary): cp1252 only refuses five bytes and read a UTF-16 file as «lido», nulls included. UTF-8 (with or
    without BOM); a table (``tabular``) not valid in UTF-8 is read as Windows-1252, and anything else is refused. Raises
    ``Recusa`` with a sentence of its own, never the codec's."""
    if b'\x00' in dados:
        raise Recusa('mal_formado', 'Arquivo com byte nulo: não parece texto (pode ser UTF-16 ou binário); salve-o em UTF-8 '
                                    'e envie de novo.')
    try:
        return dados.decode('utf-8-sig'), 'utf-8'
    except UnicodeDecodeError as exc:
        if not tabular:
            raise Recusa('codificacao', f'Arquivo fora de UTF-8 (byte {dados[exc.start]:#04x} na posição {exc.start}); '
                                        'salve-o em UTF-8 e envie de novo.') from None
    try:
        return dados.decode('cp1252'), 'windows-1252'
    except UnicodeDecodeError as exc:
        raise Recusa('codificacao', f'Arquivo nem em UTF-8 nem em Windows-1252 (byte {dados[exc.start]:#04x} na posição '
                                    f'{exc.start}); salve-o em UTF-8 e envie de novo.') from None


def _dialeto(amostra: str):
    try:
        detector = csv.Sniffer()
        detector.preferred = list(PREFERIDOS)
        dialeto = detector.sniff(amostra, delimiters=DELIMITADORES)
        return dialeto.delimiter, dialeto.quotechar or '"'
    except csv.Error:
        return ',', '"'


def ler_csv(source: Path, *, limite_total=None, limite_membro=None) -> dict:
    """Sections of the located copy: ``cabecalho`` and one ``linha N`` per record with a non-empty cell.

    Raises ``Recusa`` for what the copy cannot represent faithfully; never writes anything."""
    teto = limite_membro or LIMITE_DESCOMPACTADO_MEMBRO
    tamanho = Path(source).stat().st_size
    if tamanho > teto:
        raise Recusa('limite', f'CSV com {tamanho} bytes, acima do teto de {teto} bytes.')
    texto, codificacao = decodificar(Path(source).read_bytes())
    avisos = []
    if codificacao == 'windows-1252':
        avisos.append('Arquivo lido como Windows-1252 (não é UTF-8 válido): conferir acentos no original.')
    if Path(source).suffix.lower() in TABULADOS:
        delimitador, aspas = '\t', '"'
    else:
        delimitador, aspas = _dialeto(texto[:AMOSTRA])
    leitor = csv.reader(io.StringIO(texto, newline=''), delimiter=delimitador, quotechar=aspas, strict=True)
    secoes, nomes, celulas, registros, vazios, multilinha, acima = [], [], 0, 0, 0, False, False
    try:
        for numero, campos in enumerate(leitor, 1):
            if leitor.line_num != numero:
                multilinha = True
            if numero == 1:
                nomes = [_nome_coluna(c) for c in campos]
                linhas = [(localizador(1, c), _valor(v)) for c, v in enumerate(campos, 1) if v.strip()]
                secoes.append(('cabecalho', linhas))
                celulas += len(linhas)
                continue
            registros += 1
            if registros > LIMITE_REGISTROS:
                raise Recusa('limite', f'CSV com mais de {LIMITE_REGISTROS} registros.')
            if acima:  # past the cell cap: only counted, so the refusal says how many there are (Maestro, 18/12)
                celulas += sum(1 for v in campos if v.strip())
                continue
            linhas = [(localizador(numero, c, nomes[c - 1] if c <= len(nomes) else ''), _valor(v))
                      for c, v in enumerate(campos, 1) if v.strip()]
            if not linhas:
                vazios += 1
                continue
            celulas += len(linhas)
            if celulas > LIMITE_CELULAS:
                acima, secoes = True, []
                continue
            secoes.append((numero, linhas))
    except csv.Error as exc:
        raise Recusa('mal_formado', f'CSV mal formado perto da linha {leitor.line_num} do arquivo ({exc}).') from None
    if acima:
        # The cap stays the XLSX's (Maestro's decision, 18/12: each million cells is ~184 MB of index in every question's
        # round). The sentence says what to do; erros.PADROES gives it a code (csv_celulas) for the screen in English.
        limite = '1 milhão' if LIMITE_CELULAS == 1_000_000 else str(LIMITE_CELULAS)
        raise Recusa('limite', f'Tem {celulas} células preenchidas, acima do limite de {limite}; envie um recorte com menos '
                               'colunas ou menos linhas (por exemplo, só as colunas da pergunta).', para_a_tela=True)
    avisos.append('A primeira linha foi tomada como cabeçalho (nomes das colunas).')
    cabecalho, por_registro = secoes[:1], secoes[1:]
    if len(por_registro) <= REGISTROS_SEPARADOS:
        secoes = cabecalho + [(f'linha {numero}', linhas) for numero, linhas in por_registro]
    else:
        secoes, bloco = list(cabecalho), []

        def fechar():
            if bloco:
                secoes.append((f'linhas {bloco[0][0]}-{bloco[-1][0]}', [linha for _, linhas in bloco for linha in linhas]))
                bloco.clear()
        tamanho = 0
        for numero, linhas in por_registro:
            if bloco and tamanho + len(linhas) > LINHAS_POR_BLOCO:
                fechar()
                tamanho = 0
            bloco.append((numero, linhas))
            tamanho += len(linhas)
        fechar()
        avisos.append(f'CSV com mais de {REGISTROS_SEPARADOS} registros: o índice os agrupa em blocos de registros inteiros, '
                      f'com até {LINHAS_POR_BLOCO} linhas cada; cada célula mantém o seu localizador L C.')
    if multilinha:
        avisos.append('Há valores com quebra de linha dentro de aspas: o número L conta registros do CSV e, a partir do '
                      'primeiro desses valores, deixa de coincidir com a linha do arquivo.')
    return {'secoes': secoes, 'delimitador': delimitador, 'codificacao': codificacao, 'avisos': avisos, 'falhas': [],
            'contagens': {'registros': registros, 'registros_vazios': vazios, 'colunas': len(nomes), 'celulas': celulas}}
