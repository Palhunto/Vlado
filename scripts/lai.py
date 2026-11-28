"""LAI na Mesa: prazo de resposta, prorrogação, janelas de recurso e de reclamação, e os avisos de vencimento.

O motor é puro: recebe o perfil do ente, o calendário e os eventos do pedido e devolve datas e avisos. Não grava nada,
não lê nenhuma apuração (``casos/``), não chama modelo nem rede e não envia e-mail. O Vlado calcula e avisa; não protocola,
não conclui que houve ilegalidade (diz que "o prazo de X, previsto em Y, venceu sem resposta registrada") e não supõe o
regulamento de um ente sem perfil.

Os **perfis** são dados versionados do projeto (``modelos/lai/perfis/<id>/<versão>.json``), criados na manutenção: cada campo
de prazo traz a norma, o artigo, o endereço e a data de conferência. Só um perfil com ``conferido: true`` entra. O pedido
guarda id, versão e hash do perfil do protocolo; uma versão nova aparece como aviso e não muda o cálculo já feito. Sem
perfil, ``SemPerfil``: nenhum cálculo de recurso (R-LAI-1).

O **calendário** (``modelos/lai/feriados.json``) traz os feriados nacionais por ano e, à parte, os pontos facultativos
federais da portaria anual do MGI, aplicados só pelos perfis que os pedem. O que conta para o vencimento é dia sem
expediente (Lei 9.784/1999, art. 66, § 1º), não só feriado: estaduais, municipais, expediente encerrado cedo e dia em que o
órgão teve expediente a pessoa confirma, por pedido. Ano sem tabela: o cálculo avisa e não adivinha.

**Contagem** (perfil federal): D0 é a data do registro; depois do corte (19h, no fuso do sistema que recebeu o pedido) ou em dia
sem expediente, D0 passa ao próximo dia útil. O dia 1 é o seguinte a D0 (Lei 9.784, art. 66: exclui o dia do começo e inclui o do
vencimento); os dias são corridos; o vencimento em dia sem expediente passa ao próximo dia útil. Ciência desconhecida: o prazo
fica ``pendente``, nunca estimado.

Os eventos que ``avaliar`` recebe já vêm com as correções aplicadas (a linha do tempo do pedido é do registro, não daqui).
Tipos: ``protocolo`` (data, hora, fuso), ``prorrogacao`` (comunicada_em, justificativa), ``resposta`` (resposta, ciencia_em),
``reclamacao`` (apresentada_em, hora), ``recurso`` (instancia, apresentado_em, hora, recebido_em, autuada_em), ``decisao``
(instancia ou ``reclamacao``, ciencia_em, resultado), ``reencaminhamento`` (novo_orgao, recebido_em, hora), ``cumprimento`` (em).
Datas em ISO (AAAA-MM-DD); a hora é HH:MM.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from functools import partial
import hashlib
import json
from pathlib import Path
import re

BASE = Path(__file__).resolve().parents[1] / 'modelos' / 'lai'
# O Brasil não tem horário de verão desde 2019: o fuso é um deslocamento fixo. Antes disso o cálculo avisa.
FUSOS = {'America/Sao_Paulo': -3, 'America/Fortaleza': -3, 'America/Recife': -3, 'America/Bahia': -3, 'America/Belem': -3,
         'America/Cuiaba': -4, 'America/Campo_Grande': -4, 'America/Manaus': -4, 'America/Porto_Velho': -4,
         'America/Boa_Vista': -4, 'America/Rio_Branco': -5, 'America/Noronha': -2}
FUSO_PADRAO = 'America/Sao_Paulo'
INICIO_DO_FUSO_FIXO = date(2019, 2, 17)  # o último horário de verão terminou nesse dia
RESPOSTAS = ('concedida', 'parcial', 'negada', 'nao_possui', 'reencaminhada', 'sem_resposta')
NEGATIVAS = ('negada', 'parcial', 'nao_possui')  # abrem a janela de recurso
RESULTADOS = ('provido', 'parcial', 'negado', 'nao_conhecido', 'infrutifera')
TIPOS_DE_EVENTO = ('protocolo', 'prorrogacao', 'resposta', 'reclamacao', 'recurso', 'decisao', 'reencaminhamento', 'cumprimento')
ID_PERFIL = re.compile(r'[a-z0-9][a-z0-9-]{0,59}')
VERSAO_PERFIL = re.compile(r'\d{4}-\d{2}-\d{2}(\.\d{1,3})?')
# Nenhuma data que a pessoa informa vem de fora deste intervalo: sem teto, 9999-12-30 estoura a conta (OverflowError) numa rota.
# O que o motor calcula a partir dela pode passar de 2100 (um prazo de 20 dias em 31/12/2100): isso não é erro, é "sem data" (a
# tabela de feriados não vai tão longe). ``ANO_CALCULADO`` só impede que uma conta estoure; nenhum prazo chega perto dele.
ANO_MINIMO, ANO_MAXIMO = 2000, 2100
ANO_CALCULADO = 2200


class ErroLai(ValueError):
    """Entrada ou dado de LAI inválido."""


class PrazoSemData(ErroLai):
    """O prazo não tem data calculável: o Vlado diz e não estima."""


class PrazoSuspenso(PrazoSemData):
    """O prazo atravessa o início de uma suspensão sem data de fim: não tem data até ela terminar."""

    def __init__(self, inicio: date, fonte=None):
        super().__init__('Há uma suspensão de prazo sem data de fim: o prazo não tem data até ela terminar.')
        self.inicio, self.fonte = inicio, fonte


class PrazoForaDaTabela(PrazoSemData):
    """O prazo termina depois do último ano que o Vlado calcula: a tabela de feriados não chega lá."""

    def __init__(self):
        super().__init__(f'O prazo termina depois de {ANO_MAXIMO}, o último ano que o Vlado calcula: sem data.')


class SemPerfil(ErroLai):
    """Não há perfil conferido para o ente: o Vlado não calcula recurso e pede os prazos à pessoa."""

    def __init__(self, perfil=None):
        super().__init__('Regulamento não cadastrado: informe os prazos, as instâncias e a norma do ente; '
                         'o Vlado não calcula recurso sem um perfil conferido.')
        self.perfil = perfil


# ---------------------------------------------------------------------------------------------------------------- tempo

def _data(valor, campo='data') -> date:
    if isinstance(valor, date) and not isinstance(valor, datetime):
        achada = valor
    elif not isinstance(valor, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', valor):
        raise ErroLai(f'{campo}: informe uma data válida (AAAA-MM-DD).')
    else:
        try:
            achada = date.fromisoformat(valor)
        except ValueError as exc:
            raise ErroLai(f'{campo}: informe uma data válida (AAAA-MM-DD).') from exc
    if not ANO_MINIMO <= achada.year <= ANO_CALCULADO:
        raise ErroLai(f'{campo}: informe uma data entre {ANO_MINIMO} e {ANO_MAXIMO}.')
    return achada


def _data_informada(valor, campo='data') -> date:
    """Uma data que a pessoa informa: de ``ANO_MINIMO`` a ``ANO_MAXIMO``. As datas que o motor calcula passam por ``_data``."""
    achada = _data(valor, campo)
    if achada.year > ANO_MAXIMO:
        raise ErroLai(f'{campo}: informe uma data entre {ANO_MINIMO} e {ANO_MAXIMO}.')
    return achada


def _hora(valor, campo='hora') -> time:
    if not isinstance(valor, str) or not re.fullmatch(r'\d{2}:\d{2}', valor):
        raise ErroLai(f'{campo}: informe a hora como HH:MM.')
    try:
        return time.fromisoformat(valor)
    except ValueError as exc:
        raise ErroLai(f'{campo}: informe a hora como HH:MM.') from exc


def _fuso(nome) -> timezone:
    """Um fuso da lista (``America/Sao_Paulo``...) ou um deslocamento (``-03:00``)."""
    if not isinstance(nome, str):
        raise ErroLai('Fuso horário inválido: informe o nome do fuso, em texto.')
    if nome in FUSOS:
        return timezone(timedelta(hours=FUSOS[nome]), nome)
    if isinstance(nome, str) and (achado := re.fullmatch(r'([+-])(\d{2}):(\d{2})', nome)):
        deslocamento = timedelta(hours=int(achado[2]), minutes=int(achado[3]))
        if deslocamento > timedelta(hours=14):
            raise ErroLai('Fuso horário inválido.')
        return timezone(-deslocamento if achado[1] == '-' else deslocamento, nome)
    raise ErroLai('Fuso horário desconhecido: use um da lista (America/Sao_Paulo...) ou um deslocamento como -03:00.')


def _utc(fuso: timezone) -> str:
    total = int(fuso.utcoffset(None).total_seconds() // 60)
    return f'UTC{"-" if total < 0 else "+"}{abs(total) // 60:02d}:{abs(total) % 60:02d}'


def _br(d) -> str:
    return _data(d).strftime('%d/%m/%Y')


def hoje_no_sistema(agora: datetime | None = None) -> date:
    """O dia de hoje no fuso do sistema (Brasília)."""
    return (agora or datetime.now(timezone.utc)).astimezone(_fuso(FUSO_PADRAO)).date()


# ---------------------------------------------------------------------------------------------------------------- dados

def _base(base) -> Path:
    return Path(base) if base is not None else BASE


def _ler(caminho: Path):
    try:
        return json.loads(caminho.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise ErroLai(f'Dado de LAI ilegível: {caminho.name}.') from exc


def _fonte(fonte, onde, chave='conferida_em'):
    """A fonte de um prazo: norma, artigo, endereço e a data em que foi conferida (``conferida_em``). Num perfil que a pessoa
    informou nada foi conferido: a data é a de quando ela informou (``informada_em``), e o nome diz isso."""
    if (not isinstance(fonte, dict) or not all(isinstance(fonte.get(c), str) and fonte[c].strip() for c in ('norma', 'artigo', 'url'))
            or not fonte['url'].startswith('https://')):
        raise ErroLai(f'Perfil inválido: {onde} precisa de norma, artigo e endereço (https) da fonte.')
    _data(fonte.get(chave), f'{onde}: {chave}')
    if chave == 'informada_em' and 'conferida_em' in fonte:
        raise ErroLai(f'Perfil inválido: {onde}: o que a pessoa informou não leva data de conferência.')


def _prazo(prazo, onde, *, nulo=False, chave='conferida_em'):
    if prazo is None and nulo:
        return
    if not isinstance(prazo, dict) or type(prazo.get('dias')) is not int or prazo['dias'] < 1:
        raise ErroLai(f'Perfil inválido: {onde} precisa de dias (inteiro positivo).')
    _fonte(prazo.get('fonte'), onde, chave)


def validar_perfil(perfil) -> dict:
    """O perfil como está no disco, conferido campo a campo: nenhum prazo sem norma, artigo, endereço e data de conferência."""
    if not isinstance(perfil, dict) or perfil.get('formato') != 1:
        raise ErroLai('Perfil inválido: formato desconhecido.')
    if not (isinstance(perfil.get('id'), str) and ID_PERFIL.fullmatch(perfil['id'])
            and isinstance(perfil.get('versao'), str) and VERSAO_PERFIL.fullmatch(perfil['versao'])
            and type(perfil.get('conferido')) is bool):
        raise ErroLai('Perfil inválido: id, versão e conferência.')
    chave = 'conferida_em' if perfil['conferido'] else 'informada_em'  # o que a pessoa informou não foi conferido
    prazo, fonte = partial(_prazo, chave=chave), partial(_fonte, chave=chave)
    ente = perfil.get('ente')
    if not isinstance(ente, dict) or not all(isinstance(ente.get(c), str) and ente[c] for c in ('esfera', 'poder', 'nome')):
        raise ErroLai('Perfil inválido: ente.')
    contagem = perfil.get('contagem')
    if not isinstance(contagem, dict) or contagem.get('tipo_dia') not in ('corrido', 'util') or contagem.get('inicio') not in (
            'dia_seguinte', 'primeiro_dia_util_subsequente'):
        raise ErroLai('Perfil inválido: contagem (dias corridos ou úteis; início no dia seguinte ou no primeiro dia útil subsequente).')
    base = contagem.get('data_base')
    if not isinstance(base, dict) or base.get('dia_sem_expediente') not in ('proximo_dia_util', 'mesmo_dia'):
        raise ErroLai('Perfil inválido: data-base.')
    corte = base.get('corte')
    if corte is not None:
        _hora(corte.get('hora') if isinstance(corte, dict) else None, 'corte')
        if corte.get('fuso') not in FUSOS:
            raise ErroLai('Perfil inválido: fuso do corte.')
        fonte(corte.get('fonte'), 'corte')
    vencimento = contagem.get('vencimento_sem_expediente')
    if not isinstance(vencimento, dict) or vencimento.get('regra') not in ('proximo_dia_util', 'mesmo_dia'):
        raise ErroLai('Perfil inválido: vencimento em dia sem expediente.')
    fonte(vencimento.get('fonte'), 'vencimento em dia sem expediente')
    calendario = contagem.get('calendario')
    parciais = calendario.get('parciais') if isinstance(calendario, dict) else None
    if parciais is not None:
        if (not isinstance(parciais, dict) or set(parciais) - {'abre_depois', 'fecha_cedo', 'nota', 'fonte'}
                or any(parciais.get(k, 'sem_expediente') not in ('com_expediente', 'sem_expediente') for k in ('abre_depois', 'fecha_cedo'))):
            raise ErroLai('Perfil inválido: o que fazer com os dias de expediente parcial (com_expediente ou sem_expediente).')
        if parciais.get('fonte') is not None:
            fonte(parciais['fonte'], 'dias de expediente parcial')
    if not isinstance(calendario, dict) or calendario.get('pontos_facultativos') not in (None, 'federal'):
        raise ErroLai('Perfil inválido: calendário.')
    resposta = perfil.get('resposta')
    if not isinstance(resposta, dict):
        raise ErroLai('Perfil inválido: resposta.')
    prazo(resposta.get('prazo'), 'prazo da resposta')
    if resposta.get('prorrogacao') is not None:
        prazo(resposta['prorrogacao'], 'prorrogação')
    omissao = perfil.get('omissao')
    if omissao is not None:
        for campo in ('abre_apos', 'prazo', 'decide'):
            prazo(omissao.get(campo) if isinstance(omissao, dict) else None, f'omissão: {campo}')
    instancias = perfil.get('instancias')
    if not isinstance(instancias, list) or not instancias:
        raise ErroLai('Perfil inválido: instâncias.')
    ids = [i.get('id') if isinstance(i, dict) else None for i in instancias]
    if len(set(ids)) != len(ids) or not all(isinstance(i, str) and ID_PERFIL.fullmatch(i) for i in ids) or 'reclamacao' in ids:
        raise ErroLai('Perfil inválido: identificadores das instâncias.')
    for inst in instancias:
        if not isinstance(inst.get('nome'), str) or not inst['nome']:
            raise ErroLai('Perfil inválido: nome da instância.')
        prazo(inst.get('recorrer'), f'{inst["id"]}: prazo para recorrer')
        if inst.get('decidir') is None:
            if not isinstance(inst.get('sem_data'), dict):
                raise ErroLai(f'Perfil inválido: {inst["id"]} não tem prazo de decisão nem a explicação da falta.')
            fonte(inst['sem_data'].get('fonte'), f'{inst["id"]}: decisão sem data')
        else:
            prazo(inst['decidir'], f'{inst["id"]}: prazo para decidir')
            if inst.get('decisao_conta_de') not in ('apresentacao', 'recebimento'):
                raise ErroLai(f'Perfil inválido: {inst["id"]}: de quando conta a decisão.')
        if inst.get('pratica_declarada') is not None:
            fonte(inst['pratica_declarada'].get('fonte'), f'{inst["id"]}: prática declarada')
    if omissao is not None and omissao.get('leva_a') not in ids:
        raise ErroLai('Perfil inválido: a reclamação leva a uma instância que o perfil não tem.')
    return perfil


def hash_do_perfil(perfil: dict) -> str:
    """O hash do conteúdo do perfil: o pedido guarda o do protocolo."""
    return hashlib.sha256(json.dumps(perfil, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def carregar_perfil(identificador, versao=None, base=None) -> dict:
    """O perfil conferido ``identificador`` (a versão mais nova, ou a pedida); ``SemPerfil`` se não houver."""
    if not isinstance(identificador, str) or not ID_PERFIL.fullmatch(identificador):
        raise SemPerfil()
    pasta = _base(base) / 'perfis' / identificador
    if versao is None:
        versoes = sorted(p.stem for p in pasta.glob('*.json') if VERSAO_PERFIL.fullmatch(p.stem)) if pasta.is_dir() else []
        encontrados = [v for v in versoes if _ler(pasta / f'{v}.json').get('conferido') is True]
        if not encontrados:
            raise SemPerfil(identificador)
        versao = encontrados[-1]
    if not isinstance(versao, str) or not VERSAO_PERFIL.fullmatch(versao) or not (pasta / f'{versao}.json').is_file():
        raise SemPerfil(identificador)
    bruto = _ler(pasta / f'{versao}.json')
    if not isinstance(bruto, dict) or bruto.get('conferido') is not True:  # rascunho: nem se valida
        raise SemPerfil(identificador)
    perfil = validar_perfil(bruto)
    if perfil['id'] != identificador or perfil['versao'] != versao:
        raise SemPerfil(identificador)
    return perfil


def listar_perfis(base=None) -> list[dict]:
    """Os perfis conferidos (a versão mais nova de cada um), em resumo. Um perfil ilegível ou sem conferência não entra."""
    pasta = _base(base) / 'perfis'
    resultado = []
    for dono in sorted(p for p in pasta.iterdir() if p.is_dir()) if pasta.is_dir() else []:
        try:
            perfil = carregar_perfil(dono.name, base=base)
        except ErroLai:
            continue
        resultado.append({'id': perfil['id'], 'versao': perfil['versao'], 'sha256': hash_do_perfil(perfil), 'ente': perfil['ente'],
                          'instancias': [{'id': i['id'], 'nome': i['nome']} for i in perfil['instancias']]})
    return resultado


def versao_mais_nova(perfil: dict, base=None) -> str | None:
    """A versão mais nova do perfil, se for outra que a do pedido (para o aviso "existe versão nova")."""
    try:
        nova = carregar_perfil(perfil['id'], base=base)['versao']
    except ErroLai:
        return None
    return nova if nova != perfil['versao'] else None


def carregar_feriados(base=None) -> dict:
    dados = _ler(_base(base) / 'feriados.json')
    if not isinstance(dados, dict) or dados.get('formato') != 1 or not isinstance(dados.get('nacionais'), dict):
        raise ErroLai('Tabela de feriados inválida.')
    return dados


# ---------------------------------------------------------------------------------------------------------- calendário

class Calendario:
    """Os dias sem expediente: fim de semana, feriado nacional, ponto facultativo federal (quando o perfil o aplica) e os
    dias que a pessoa confirmou. ``motivo(d)`` diz por quê, ou ``None`` se o dia é útil."""

    def __init__(self, nacionais, facultativos, extras, anos_nacionais, anos_facultativos, usa_facultativos, pendentes, suspensoes=(),
                 parciais=None):
        self.nacionais, self.facultativos, self.extras = nacionais, facultativos, extras
        self.parciais = parciais or {}  # o que o perfil faz com os dias de expediente parcial (abre_depois, fecha_cedo)
        self.anos_nacionais, self.anos_facultativos = anos_nacionais, anos_facultativos
        self.usa_facultativos, self.pendentes = usa_facultativos, pendentes
        self.suspensoes = tuple(suspensoes)  # (início, fim ou None, fonte): os dias suspensos não contam no prazo

    def suspenso(self, d: date) -> bool:
        return any(inicio <= d and (fim is None or d <= fim) for inicio, fim, _ in self.suspensoes)

    def suspensao_em_aberto(self):
        """A primeira suspensão sem data de fim, ou ``None``: com ela os prazos futuros não têm data."""
        return next(((inicio, fonte) for inicio, fim, fonte in self.suspensoes if fim is None), None)

    def motivo(self, d: date) -> str | None:
        if d.weekday() >= 5:
            return 'fim_de_semana'
        if d in self.extras:
            return 'dia_informado'
        if d in self.nacionais:
            return 'feriado_nacional'
        if self.usa_facultativos and d in self.facultativos:
            return None if self._com_expediente(d) else 'ponto_facultativo'
        return None

    def _com_expediente(self, d: date) -> bool:
        """Dia de expediente parcial que o perfil conta como dia com expediente (o órgão abre depois, às 14h, e fecha na hora normal)."""
        tipo = self.facultativos[d].get('parcial_tipo')
        return bool(tipo) and self.parciais.get(tipo) == 'com_expediente'

    def nota(self, d: date) -> str | None:
        """A nota de um dia que o Vlado conta como de expediente mesmo sendo ponto facultativo parcial; a pessoa confirma o contrário."""
        if d in self.extras or not (self.usa_facultativos and d in self.facultativos and self._com_expediente(d)):
            return None
        dia = self.facultativos[d]
        return (f'{dia["nome"]} ({dia["parcial"]}): o órgão abre depois e fecha na hora normal, então o Vlado conta o dia como de expediente '
                '(Lei 9.784, art. 66, § 1º). Se o órgão ficou fechado, confirme o dia como sem expediente.')

    def util(self, d: date) -> bool:
        return self.motivo(d) is None

    def a_partir_de(self, d: date) -> date:
        """``d`` se for dia útil; senão o próximo."""
        while not self.util(d):
            d += timedelta(days=1)
        return d

    def depois_de(self, d: date) -> date:
        """O primeiro dia útil depois de ``d``."""
        return self.a_partir_de(d + timedelta(days=1))

    def nome(self, d: date) -> str | None:
        return (self.extras.get(d) or self.nacionais.get(d) or (self.facultativos.get(d) or {}).get('nome')) if self.motivo(d) not in (
            None, 'fim_de_semana') else None

    def avisos(self, datas) -> list[dict]:
        """Os anos de ``datas`` que o calendário não cobre: sem tabela, o Vlado diz e não adivinha."""
        avisos = []
        for ano in sorted({d.year for d in datas}):
            if ano not in self.anos_nacionais:
                avisos.append({'codigo': 'feriados_nacionais_ausentes', 'nivel': 'atencao', 'ano': ano,
                               'texto': f'Não há tabela de feriados nacionais de {ano}; confira os dias sem expediente do prazo.'})
            elif ano in self.pendentes:
                avisos.append({'codigo': 'portaria_do_ano_pendente', 'nivel': 'info', 'ano': ano, 'texto': self.pendentes[ano]})
            if self.usa_facultativos and ano not in self.anos_facultativos:
                avisos.append({'codigo': 'pontos_facultativos_ausentes', 'nivel': 'atencao', 'ano': ano,
                               'texto': f'A portaria dos pontos facultativos federais de {ano} não está cadastrada: o prazo não os '
                                        'considera. Confirme os dias sem expediente do órgão.'})
        return avisos


def _fonte_da_suspensao(fonte) -> bool:
    """A fonte de uma suspensão: a norma e, de onde ela vem, um endereço https, um anexo (documento já cadastrado na apuração, com o
    hash) ou os dois. Ofício e portaria sem endereço entram como anexo."""
    if not isinstance(fonte, dict) or set(fonte) - {'norma', 'artigo', 'url', 'anexo'}:
        return False
    if not isinstance(fonte.get('norma'), str) or not fonte['norma'].strip() or not isinstance(fonte.get('artigo', ''), str):
        return False
    url, anexo = fonte.get('url'), fonte.get('anexo')
    if url is None and anexo is None:
        return False
    if url is not None and (not isinstance(url, str) or not url.startswith('https://')):
        return False
    if anexo is not None and (not isinstance(anexo, dict) or set(anexo) - {'documento_id', 'sha256', 'nome_recebido'}
                              or not isinstance(anexo.get('documento_id'), str) or not isinstance(anexo.get('sha256'), str)):
        return False
    return True


def montar_calendario(perfil: dict, feriados: dict, extras=(), desmarcados=(), suspensoes=()) -> Calendario:
    """O calendário de um pedido. ``extras``: dias sem expediente que a pessoa confirma (``{"data", "nome"}``).
    ``desmarcados``: datas de ponto facultativo em que o órgão teve expediente (a pessoa desmarca). ``suspensoes``: períodos
    em que os prazos não correm, por norma excepcional (``{"inicio", "fim" ou None, "fonte"}``; Lei 9.784, art. 67)."""
    nacionais, anos_nacionais, pendentes = {}, set(), {}
    for ano, bloco in feriados['nacionais'].items():
        anos_nacionais.add(int(ano))
        for dia in bloco['dias']:
            nacionais[_data(dia['data'])] = dia['nome']
        if bloco.get('portaria') is None and bloco.get('aviso'):
            pendentes[int(ano)] = bloco['aviso']
    usa = perfil['contagem']['calendario'].get('pontos_facultativos') == 'federal'
    facultativos, anos_facultativos = {}, set()
    retirados = {_data_informada(d, 'desmarcado') for d in desmarcados}
    if usa:
        for ano, bloco in (feriados.get('pontos_facultativos_federais') or {}).items():
            anos_facultativos.add(int(ano))
            for dia in bloco['dias']:
                if _data(dia['data']) not in retirados:
                    facultativos[_data(dia['data'])] = {'nome': dia['nome'], 'parcial': dia.get('parcial'),
                                                        'parcial_tipo': dia.get('parcial_tipo')}
    informados = {}
    for item in extras:
        if not isinstance(item, dict) or not isinstance(item.get('nome'), str) or not item['nome'].strip():
            raise ErroLai('Dia sem expediente: informe a data e o nome.')
        informados[_data_informada(item.get('data'), 'Dia sem expediente')] = item['nome'].strip()
    periodos = []
    for item in suspensoes:
        if not isinstance(item, dict):
            raise ErroLai('Suspensão de prazo inválida.')
        inicio = _data_informada(item.get('inicio'), 'Início da suspensão')
        fim = _data_informada(item['fim'], 'Fim da suspensão') if item.get('fim') else None
        if fim is not None and fim < inicio:
            raise ErroLai('O fim da suspensão não pode vir antes do início.')
        fonte = item.get('fonte')
        if not _fonte_da_suspensao(fonte):
            raise ErroLai('Suspensão de prazo: a fonte pede a norma e o endereço (https) ou um anexo cadastrado (um ofício, por exemplo); '
                          'sem ela o Vlado não suspende a contagem.')
        periodos.append((inicio, fim, fonte))
    return Calendario(nacionais, facultativos, informados, anos_nacionais, anos_facultativos, usa, pendentes, sorted(
        periodos, key=lambda p: p[0]), perfil['contagem']['calendario'].get('parciais'))


# -------------------------------------------------------------------------------------------------------------- normas

def _norma(fonte: dict) -> str:
    return f'{fonte["norma"]} ({fonte["artigo"]})'


def _curta(fonte: dict) -> str:
    """A citação dos avisos: a mesma forma do perfil, norma e entre parênteses o artigo."""
    return _norma(fonte)


# --------------------------------------------------------------------------------------------------------------- prazos

def data_base(perfil, cal, protocolo, *, exigir_hora=True) -> dict:
    """D0 do pedido, do recurso ou da reclamação: a data do registro; depois do corte, ou em dia sem expediente, o próximo dia
    útil. ``protocolo``: ``{"data", "hora", "fuso"}``. Sem a hora, onde o perfil tem corte, o resultado é ``pendente``."""
    dados = perfil['contagem']['data_base']
    corte = dados.get('corte')
    registro = _data_informada(protocolo.get('data'), 'Data do protocolo')
    avisos = []
    hora = protocolo.get('hora')
    if corte and not hora and exigir_hora:
        return {'estado': 'pendente', 'falta': ['hora_do_protocolo'],
                'texto': 'Informe a hora do protocolo: depois do corte das '
                         f'{corte["hora"]} a contagem começa no dia útil seguinte.'}
    sistema = _fuso(corte['fuso']) if corte else _fuso(protocolo.get('fuso') or FUSO_PADRAO)
    local = sistema_dt = None
    if hora:
        pessoa = _fuso(protocolo.get('fuso') or (corte or {}).get('fuso') or FUSO_PADRAO)
        local = datetime.combine(registro, _hora(hora), tzinfo=pessoa)
        sistema_dt = local.astimezone(sistema)
        if pessoa.utcoffset(None) != sistema.utcoffset(None):
            avisos.append({'codigo': 'fuso_diferente', 'nivel': 'atencao',
                           'texto': f'A hora foi informada em {pessoa.tzname(None)} ({_utc(pessoa)}) e a contagem vale no fuso '
                                    f'do sistema que recebeu o pedido ({sistema.tzname(None)}, {_utc(sistema)}): no horário do '
                                    f'sistema o registro foi às {sistema_dt:%H:%M} de {sistema_dt:%d/%m/%Y}.'})
    if registro < INICIO_DO_FUSO_FIXO:
        avisos.append({'codigo': 'fuso_anterior_a_2019', 'nivel': 'info',
                       'texto': 'Antes de 2019 o Brasil teve horário de verão: confirme a hora do registro no fuso do sistema.'})
    dia = sistema_dt.date() if sistema_dt else registro
    depois = bool(corte and sistema_dt and sistema_dt.time() >= _hora(corte['hora']))
    motivo = 'depois_do_corte' if depois else (
        'dia_sem_expediente' if dados['dia_sem_expediente'] == 'proximo_dia_util' and not cal.util(dia) else None)
    d0 = cal.depois_de(dia) if motivo else dia
    return {'estado': 'calculado', 'd0': d0.isoformat(), 'registro': dia.isoformat(), 'movido': motivo is not None,
            'motivo': motivo, 'avisos': avisos,
            'texto': (f'O registro de {_br(dia)}{" depois das " + corte["hora"] if motivo == "depois_do_corte" else " em dia sem expediente"}'
                      f' conta como de {_br(d0)}.') if motivo else None}


def _proximo_dia_do_vencimento(cal, bruta: date) -> date:
    """O vencimento que cai em dia sem expediente passa ao próximo dia útil que não esteja suspenso. Se o próximo dia livre fica
    depois do início de uma suspensão sem fim, o prazo não tem data."""
    dia = bruta
    while not cal.util(dia) or cal.suspenso(dia):
        dia += timedelta(days=1)
        aberta = cal.suspensao_em_aberto()
        if aberta and dia >= aberta[0]:
            raise PrazoSuspenso(*aberta)
    return dia


def fim_do_prazo(perfil, cal, base, dias: int) -> dict:
    """O dia em que vence um prazo de ``dias`` dias contado de ``base`` (corridos, ou úteis se o perfil assim disser), com o
    ajuste para o próximo dia útil quando o vencimento cai em dia sem expediente. Os dias suspensos não contam."""
    base = _data(base)
    if base.year > ANO_MAXIMO:
        raise PrazoForaDaTabela()
    contagem = perfil['contagem']
    saltados = 0
    if contagem['tipo_dia'] == 'corrido' and not cal.suspensoes:
        if contagem['inicio'] == 'dia_seguinte':
            bruta = base + timedelta(days=dias)
        else:  # o marco é o primeiro dia útil subsequente e conta como o dia 1
            bruta = cal.depois_de(base) + timedelta(days=dias - 1)
    else:  # dia a dia: só conta o dia que não está suspenso (e, nos prazos em dias úteis, o que tem expediente)
        dia = base + timedelta(days=1) if contagem['inicio'] == 'dia_seguinte' else cal.depois_de(base)
        contados = 0
        while True:
            if cal.suspenso(dia):
                saltados += 1
            elif contagem['tipo_dia'] == 'corrido' or cal.util(dia):
                contados += 1
                if contados == dias:
                    break
            dia += timedelta(days=1)
            if cal.suspensao_em_aberto() and dia >= cal.suspensao_em_aberto()[0]:
                raise PrazoSuspenso(*cal.suspensao_em_aberto())
        bruta = dia
    final = bruta if contagem['tipo_dia'] == 'util' else (
        _proximo_dia_do_vencimento(cal, bruta) if contagem['vencimento_sem_expediente']['regra'] == 'proximo_dia_util' else bruta)
    if final.year > ANO_MAXIMO:
        raise PrazoForaDaTabela()
    pulou = final != bruta and any(cal.suspenso(bruta + timedelta(days=n)) for n in range((final - bruta).days))
    return {'data': final.isoformat(), 'bruta': bruta.isoformat(), 'dias': dias, 'ajustado': final != bruta,
            'motivo_do_ajuste': cal.motivo(bruta) if final != bruta else None,
            'nome_do_dia': cal.nome(bruta) if final != bruta else None,
            **({'ajustado_por_suspensao': True} if pulou else {}),
            **({'nota_do_dia': cal.nota(final)} if cal.nota(final) else {}),  # o dia em que o prazo termina: a Cinzas depois do Carnaval também
            **({'dias_suspensos': saltados} if saltados else {})}


def calcular(perfil, cal, protocolo) -> dict:
    """O que se sabe só com o protocolo: D0, os dois vencimentos da resposta (com e sem prorrogação) e a janela da reclamação
    por omissão. ``lai-calcular``: não grava nada."""
    base = data_base(perfil, cal, protocolo)
    if base['estado'] == 'pendente':
        return {'estado': 'pendente', 'perfil': _id_do_perfil(perfil), 'falta': base['falta'], 'texto': base['texto']}
    d0 = _data(base['d0'])
    try:
        return _prazos_do_protocolo(perfil, cal, base, d0)
    except PrazoSemData as exc:  # o prazo passa do último ano que o Vlado calcula: diz e não estima
        return {'estado': 'sem_data', 'perfil': _id_do_perfil(perfil), 'd0': base['d0'], 'texto': str(exc), 'avisos': list(base['avisos'])}


def _prazos_do_protocolo(perfil, cal, base, d0) -> dict:
    resposta = perfil['resposta']
    inicial = fim_do_prazo(perfil, cal, d0, resposta['prazo']['dias'])
    saida = {'estado': 'calculado', 'perfil': _id_do_perfil(perfil), 'd0': base['d0'], 'movido': base['movido'],
             'motivo': base['motivo'], 'texto_da_data_base': base['texto'],
             'resposta': {'inicial': {**inicial, 'norma': _norma(resposta['prazo']['fonte'])}}}
    datas = [d0, _data(inicial['data'])]
    if resposta.get('prorrogacao'):
        prorrogado = fim_do_prazo(perfil, cal, d0, resposta['prazo']['dias'] + resposta['prorrogacao']['dias'])
        saida['resposta']['prorrogado'] = {**prorrogado, 'norma': _norma(resposta['prorrogacao']['fonte'])}
        datas.append(_data(prorrogado['data']))
    if perfil.get('omissao'):
        abre = d0 + timedelta(days=perfil['omissao']['abre_apos']['dias'])
        fecha = fim_do_prazo(perfil, cal, abre, perfil['omissao']['prazo']['dias'])
        saida['reclamacao_por_omissao'] = {'abre': abre.isoformat(), 'fecha': fecha, 'autoridade': perfil['omissao']['autoridade'],
                                           'norma': _norma(perfil['omissao']['prazo']['fonte']), **_abre_util(cal, abre)}
        datas += [abre, _data(fecha['data'])]
    saida['avisos'] = [*base['avisos'], *cal.avisos(datas)]
    return saida


def _abre_util(cal, abre: date) -> dict:
    """O 30º dia é o dia em que a janela da reclamação começa a contar (o decreto diz que o prazo "começará trinta dias após" o pedido).
    Quando ele cai em dia sem expediente, ``abre_util`` diz o primeiro dia útil dali, para a tela mostrar quando dá para reclamar; o
    cálculo da janela não muda: ela fecha 10 dias depois do 30º dia."""
    util = cal.a_partir_de(abre)
    return {'abre_util': util.isoformat()} if util != abre else {}


def _id_do_perfil(perfil) -> dict:
    return {'id': perfil['id'], 'versao': perfil['versao'], 'sha256': hash_do_perfil(perfil), 'conferido': perfil['conferido'],
            'informado_por': perfil.get('informado_por')}


def _texto_curto(valor, campo, maximo):
    if not isinstance(valor, str) or not valor.strip() or len(valor) > maximo:
        raise ErroLai(f'{campo}: informe um texto de até {maximo} caracteres.')
    return valor.strip()


def _dias(valor, campo, *, minimo=1, maximo=365):
    if type(valor) is not int or not minimo <= valor <= maximo:
        raise ErroLai(f'{campo}: informe um número de dias entre {minimo} e {maximo}.')
    return valor


def perfil_informado(dados, ente: dict, informado_por: str, em) -> dict:
    """O perfil de um ente sem perfil conferido, montado com os prazos que a pessoa leu no regulamento. Nunca é conferido:
    ``conferido: False`` e ``informado_por`` ficam no perfil, e cada data calculada com ele leva a marca "pelos prazos que
    {pessoa} informou, não conferidos pelo Vlado". O Vlado não supõe o que a pessoa não disse: a data-base é a do registro (sem
    corte de hora), e só o vencimento em dia sem expediente passa ao próximo dia útil (Lei 9.784, art. 66, § 1º).

    ``dados``: ``{"norma": {"nome", "artigo", "url"}, "resposta_dias", "prorrogacao_dias" (opcional), "tipo_dia"
    ("corridos"|"uteis"), "inicio" ("dia_seguinte"|"primeiro_dia_util_seguinte"), "instancias": [{"nome", "recorrer_dias",
    "decidir_dias" (opcional)}]}``."""
    if not isinstance(ente, dict):
        raise ErroLai('Prazos informados: o ente pede esfera, poder e nome.')
    if not isinstance(dados, dict) or set(dados) - {'norma', 'resposta_dias', 'prorrogacao_dias', 'tipo_dia', 'inicio', 'instancias'}:
        raise ErroLai('Prazos informados: campos inválidos.')
    norma = dados.get('norma')
    if not isinstance(norma, dict) or set(norma) != {'nome', 'artigo', 'url'}:
        raise ErroLai('Prazos informados: a norma pede nome, artigo e endereço.')
    url = _texto_curto(norma['url'], 'Endereço da norma', 500)
    if not url.startswith('https://'):
        raise ErroLai('Endereço da norma: use um endereço que comece com https://.')
    em = _data_informada(em, 'Data da informação').isoformat()
    fonte_informada = {'norma': _texto_curto(norma['nome'], 'Nome da norma', 300), 'artigo': _texto_curto(norma['artigo'], 'Artigo', 200),
                       'url': url, 'informada_em': em}  # a data de quando a pessoa informou; o Vlado não conferiu nada
    tipo = {'corridos': 'corrido', 'uteis': 'util'}.get(dados.get('tipo_dia') if isinstance(dados.get('tipo_dia'), str) else None)
    inicio = {'dia_seguinte': 'dia_seguinte', 'primeiro_dia_util_seguinte': 'primeiro_dia_util_subsequente'}.get(
        dados.get('inicio') if isinstance(dados.get('inicio'), str) else None)
    if not tipo or not inicio:
        raise ErroLai('Prazos informados: escolha o tipo de dia e o início da contagem.')
    instancias_pedidas = dados.get('instancias')
    if not isinstance(instancias_pedidas, list) or not 1 <= len(instancias_pedidas) <= 8:
        raise ErroLai('Prazos informados: informe de 1 a 8 instâncias.')
    instancias = []
    for numero, item in enumerate(instancias_pedidas, 1):
        if not isinstance(item, dict) or set(item) - {'nome', 'recorrer_dias', 'decidir_dias'}:
            raise ErroLai('Prazos informados: instância inválida.')
        decidir = item.get('decidir_dias')
        instancia = {'id': f'instancia-{numero}', 'nome': _texto_curto(item.get('nome'), 'Nome da instância', 200),
                     'recorrer': {'dias': _dias(item.get('recorrer_dias'), 'Dias para recorrer'), 'fonte': fonte_informada}}
        if decidir is None:
            instancia.update(decidir=None, sem_data={'texto': 'o regulamento informado não traz prazo para esta decisão', 'fonte': fonte_informada})
        else:
            instancia.update(decidir={'dias': _dias(decidir, 'Dias para decidir'), 'fonte': fonte_informada}, decisao_conta_de='apresentacao')
        instancias.append(instancia)
    resposta = {'prazo': {'dias': _dias(dados.get('resposta_dias'), 'Prazo de resposta'), 'fonte': fonte_informada}}
    prorrogacao = dados.get('prorrogacao_dias')
    if prorrogacao not in (None, 0):
        resposta['prorrogacao'] = {'dias': _dias(prorrogacao, 'Prorrogação'), 'justificativa_exigida': False, 'fonte': fonte_informada}
    perfil = {
        'formato': 1, 'id': 'informado-pela-pessoa', 'versao': em, 'conferido': False, 'conferido_em': None,
        'informado_por': _texto_curto(informado_por, 'Quem informou', 200),
        'origem_da_conferencia': 'Prazos informados pela pessoa a partir do regulamento do ente; não conferidos pelo Vlado.',
        'ente': {k: _texto_curto(ente.get(k), f'Ente ({k})', 200) for k in ('esfera', 'poder', 'nome')},
        'normas': [{'id': 'INFORMADA', 'nome': fonte_informada['norma'], 'url': url}],
        'contagem': {'tipo_dia': tipo, 'inicio': inicio,
                     'data_base': {'corte': None, 'dia_sem_expediente': 'mesmo_dia'},
                     'vencimento_sem_expediente': {'regra': 'proximo_dia_util', 'fonte': {
                         'norma': 'Lei 9.784/1999 (convenção do Vlado para prazos informados; não conferida)', 'artigo': 'art. 66, § 1º',
                         'url': 'https://www.planalto.gov.br/ccivil_03/leis/l9784.htm', 'informada_em': em}},
                     'calendario': {'feriados_nacionais': True, 'pontos_facultativos': None}},
        'resposta': resposta, 'omissao': None, 'instancias': instancias, 'recurso_perdido': None,
        'observacoes': ['Perfil montado com os prazos que a pessoa informou. Não conferido pelo Vlado.']}
    return validar_perfil(perfil)


def conferir_prorrogacao(perfil, cal, d0, prorrogacao) -> list[dict]:
    """R-LAI-4: avisos, sem conclusão. A justificativa tem de chegar antes do fim do prazo inicial e ser expressa."""
    config = perfil['resposta'].get('prorrogacao')
    if not config:
        return []
    inicial = fim_do_prazo(perfil, cal, d0, perfil['resposta']['prazo']['dias'])
    avisos = []
    comunicada = prorrogacao.get('comunicada_em')
    if comunicada is not None and _data(comunicada, 'Comunicação da prorrogação') > _data(inicial['data']):
        regra = config.get('antes_do_fim_do_prazo') or config['fonte']
        avisos.append({'codigo': 'prorrogacao_depois_do_prazo', 'nivel': 'atencao',
                       'texto': f'A prorrogação foi comunicada em {_br(comunicada)}, depois do prazo inicial de '
                                f'{perfil["resposta"]["prazo"]["dias"]} dias (vencido em {_br(inicial["data"])}), previsto em {_curta(regra)}. '
                                'O vencimento original aparece como vencido e o prorrogado como alegado; o Vlado não decide qual vale.'})
    if config.get('justificativa_exigida') and not prorrogacao.get('justificativa'):
        avisos.append({'codigo': 'prorrogacao_sem_justificativa', 'nivel': 'atencao',
                       'texto': f'Não há justificativa registrada para a prorrogação; a norma exige justificativa expressa, prevista em {_curta(config["fonte"])}.'})
    return avisos


# ----------------------------------------------------------------------------------------------------- linha do tempo

def _normalizar(eventos) -> list[dict]:
    if not isinstance(eventos, list) or not eventos:
        raise ErroLai('O pedido precisa de ao menos o protocolo.')
    normais = []
    for evento in eventos:
        if not isinstance(evento, dict) or evento.get('tipo') not in TIPOS_DE_EVENTO:
            raise ErroLai('Evento de LAI desconhecido.')
        normais.append(evento)
    if normais[0]['tipo'] != 'protocolo' or sum(e['tipo'] == 'protocolo' for e in normais) != 1:
        raise ErroLai('O primeiro evento do pedido é o protocolo, e só há um.')
    for evento in normais:
        if evento['tipo'] == 'resposta' and evento.get('resposta') not in RESPOSTAS:
            raise ErroLai('Tipo de resposta desconhecido.')
        if evento['tipo'] == 'decisao' and evento.get('resultado') not in RESULTADOS:
            raise ErroLai('Resultado de decisão desconhecido.')
    return normais


def _ultimo(eventos, tipo, **filtros):
    achados = [e for e in eventos if e['tipo'] == tipo and all(e.get(k) == v for k, v in filtros.items())]
    return achados[-1] if achados else None


def _opcional(evento, campo):
    valor = evento.get(campo) if evento else None
    return _data(valor, campo) if valor else None


def avaliar(perfil, cal, eventos, hoje) -> dict:
    """A situação do pedido: cada etapa com suas datas, e os avisos de ``hoje``. Derivada dos eventos a cada leitura."""
    hoje = _data(hoje, 'hoje')
    eventos = _normalizar(eventos)
    inicio, atuais, cadeias = eventos[0], [], []
    for evento in eventos[1:]:
        if evento['tipo'] == 'reencaminhamento':
            cadeias.append(_cadeia(perfil, cal, inicio, atuais, hoje, primeira=not cadeias and not inicio.get('reencaminhado'),
                                   reencaminhada_a=evento))
            inicio = {'tipo': 'protocolo', 'data': evento.get('recebido_em'), 'hora': evento.get('hora'), 'fuso': evento.get('fuso'),
                      'reencaminhado': True}
            atuais = []
        else:
            atuais.append(evento)
    cadeias.append(_cadeia(perfil, cal, inicio, atuais, hoje, primeira=not cadeias and not inicio.get('reencaminhado')))
    ultima = cadeias[-1]
    return {'perfil': _id_do_perfil(perfil), 'cadeias': cadeias, 'avisos': ultima['avisos'], 'hoje': hoje.isoformat()}


def _aviso_suspenso(inicio: date, fonte, hoje: date) -> dict:
    """Uma suspensão sem data de fim: o prazo que a atravessa não tem data até ela terminar. O Vlado diz e não estima."""
    norma = f' ({fonte["norma"]})' if isinstance(fonte, dict) and fonte.get('norma') else ''
    if inicio <= hoje:
        texto = f'Os prazos estão suspensos desde {_br(inicio)}, sem data de fim registrada{norma}. O Vlado recalcula quando a suspensão terminar.'
    else:
        texto = (f'Os prazos serão suspensos a partir de {_br(inicio)}, sem data de fim registrada{norma}. O que termina antes dessa data '
                 'segue com a data calculada; o que passa dela fica sem data até a suspensão terminar.')
    return {'codigo': 'prazos_suspensos', 'nivel': 'atencao', 'data': inicio.isoformat(), 'texto': texto}


def _registrar_suspensao(avisos: list, exc: PrazoSemData, hoje: date) -> None:
    """O aviso de um prazo sem data, uma vez: pela suspensão sem fim ou por passar do último ano que se calcula."""
    if isinstance(exc, PrazoSuspenso):
        if not any(a['codigo'] == 'prazos_suspensos' for a in avisos):
            avisos.append(_aviso_suspenso(exc.inicio, exc.fonte, hoje))
    elif not any(a['codigo'] == 'prazo_fora_da_tabela' for a in avisos):
        avisos.append({'codigo': 'prazo_fora_da_tabela', 'nivel': 'atencao', 'data': None, 'texto': str(exc)})


# O que não depende do prazo informado pela pessoa: fuso, tabelas de feriados que faltam e a suspensão.
SEM_MARCA_DE_INFORMADO = ('fuso_diferente', 'fuso_anterior_a_2019', 'feriados_nacionais_ausentes', 'portaria_do_ano_pendente',
                          'pontos_facultativos_ausentes', 'prazos_suspensos', 'prazo_fora_da_tabela')


def _marcar_informado(perfil, avisos: list) -> list:
    """Cada aviso de prazo calculado com os prazos que a pessoa informou diz isso: o Vlado não os conferiu."""
    quem = perfil.get('informado_por')
    if perfil.get('conferido') or not quem:
        return avisos
    for aviso in avisos:
        if aviso['codigo'] not in SEM_MARCA_DE_INFORMADO and not aviso.get('informado_pela_pessoa'):
            aviso['informado_pela_pessoa'] = quem
            aviso['texto'] = f'{aviso["texto"]} (Pelos prazos que {quem} informou, não conferidos pelo Vlado.)'
    return avisos


def _prazo_legal_vencido(inst, decisao_vence, hoje, perfil):
    texto = (f'O prazo de {inst["decidir"]["dias"]} dias para a decisão ({inst["nome"]}), previsto em '
             f'{_curta(inst["decidir"]["fonte"])}, venceu em {_br(decisao_vence)} sem decisão registrada.')
    if inst.get('pratica_declarada'):
        texto += f' Na prática, {inst["pratica_declarada"]["texto"]} ({inst["pratica_declarada"]["fonte"]["norma"]}).'
    return {'codigo': 'decisao_vencida', 'nivel': 'vencido', 'instancia': inst['id'], 'data': decisao_vence.isoformat(), 'texto': texto}


def _cadeia(perfil, cal, inicio, eventos, hoje, *, primeira, reencaminhada_a=None) -> dict:
    base = data_base(perfil, cal, inicio, exigir_hora=primeira)
    if base['estado'] == 'pendente':
        return {'estado': 'pendente', 'falta': base['falta'], 'texto': base['texto'], 'etapas': [], 'avisos': []}
    d0 = _data(base['d0'])
    avisos, datas = list(base['avisos']), [d0]
    etapas = []

    sem_data = []  # por que um prazo ficou sem data: a suspensão sem fim ou o último ano que se calcula

    def fim(origem, dias_):
        """O vencimento, ou ``None`` se o prazo não tem data (suspensão sem fim, ou depois do último ano; o aviso entra)."""
        try:
            return fim_do_prazo(perfil, cal, origem, dias_)
        except PrazoSemData as exc:
            sem_data.append(exc)
            _registrar_suspensao(avisos, exc, hoje)
            return None

    # ------------------------------------------------------------------ resposta
    resposta_cfg = perfil['resposta']
    dias = resposta_cfg['prazo']['dias']
    inicial = fim(d0, dias)
    if inicial is None:  # a resposta não tem data: nada adiante tem
        if isinstance(sem_data[0], PrazoSuspenso):
            return {'estado': 'suspenso', 'd0': base['d0'], 'etapas': [], 'avisos': _marcar_informado(perfil, avisos),
                    'suspensao': {'inicio': cal.suspensao_em_aberto()[0].isoformat()}}
        return {'estado': 'sem_data', 'd0': base['d0'], 'etapas': [], 'avisos': _marcar_informado(perfil, avisos)}
    etapa = {'id': 'resposta', 'nome': 'Resposta do órgão', 'd0': base['d0'], 'movido': base['movido'], 'motivo_da_data_base': base['motivo'],
             'vencimento_inicial': {**inicial, 'norma': _norma(resposta_cfg['prazo']['fonte'])}}
    efetivo = _data(inicial['data'])
    datas.append(efetivo)
    prorrogacao = _ultimo(eventos, 'prorrogacao')
    if resposta_cfg.get('prorrogacao'):
        prorrogado = fim(d0, dias + resposta_cfg['prorrogacao']['dias'])
        if prorrogado:
            etapa['vencimento_prorrogado'] = {**prorrogado, 'norma': _norma(resposta_cfg['prorrogacao']['fonte']),
                                               'estado': 'alegado' if prorrogacao else 'se_houver_prorrogacao'}
            datas.append(_data(prorrogado['data']))
        else:
            etapa['prorrogado_sem_data'] = ({'suspensa_desde': cal.suspensao_em_aberto()[0].isoformat()} if isinstance(sem_data[-1], PrazoSuspenso)
                                            else {'fora_da_tabela': True})
    if prorrogacao and 'vencimento_prorrogado' in etapa:
        conferencia = conferir_prorrogacao(perfil, cal, d0, prorrogacao)
        etapa['prorrogacao'] = {'comunicada_em': prorrogacao.get('comunicada_em'), 'justificativa': bool(prorrogacao.get('justificativa')),
                                'avisos': conferencia}
        avisos += conferencia
        efetivo = _data(etapa['vencimento_prorrogado']['data'])
        if hoje > _data(inicial['data']):
            etapa['vencimento_inicial']['situacao'] = 'vencido'
    elif prorrogacao and 'prorrogado_sem_data' in etapa:  # prorrogada, e o novo prazo atravessa a suspensão: não há data para comparar
        efetivo = None
    resposta = _ultimo(eventos, 'resposta')
    tipo_resposta = (resposta or {}).get('resposta')
    cumprimento = _ultimo(eventos, 'cumprimento')
    ciencia_resposta = _opcional(resposta, 'ciencia_em')
    if resposta and tipo_resposta != 'sem_resposta':
        etapa.update(estado='respondida', resposta={'tipo': tipo_resposta, 'ciencia_em': resposta.get('ciencia_em')})
    elif efetivo is None or hoje <= efetivo:
        etapa['estado'] = 'aguardando'
    else:
        etapa['estado'] = 'vencida_sem_resposta_registrada'
    etapas.append(etapa)
    sem_resposta = etapa['estado'] in ('aguardando', 'vencida_sem_resposta_registrada') or tipo_resposta == 'sem_resposta'
    if cumprimento:
        etapa['cumprimento'] = {'em': cumprimento.get('em')}
    # avisos do prazo da resposta (R-LAI-9): 5 dias antes, 1 dia antes e no dia
    if sem_resposta and not cumprimento and efetivo is not None:
        falta = (efetivo - hoje).days
        norma = _curta(resposta_cfg['prazo']['fonte'])
        if falta in (5, 1, 0):
            avisos.append({'codigo': 'resposta_vence', 'nivel': 'info' if falta == 5 else 'atencao', 'data': efetivo.isoformat(), 'dias': falta,
                           'texto': f'O prazo de {dias} dias para a resposta, previsto em {norma}, vence '
                                    f'{"hoje" if falta == 0 else "em " + str(falta) + (" dia" if falta == 1 else " dias")} ({_br(efetivo)}).'})
        elif falta < 0:
            config = perfil.get('omissao')
            if config:
                abre_o = d0 + timedelta(days=config['abre_apos']['dias'])
                fecha_o = fim(abre_o, config['prazo']['dias'])
                cabivel = (f' Cabível: reclamação por omissão, à {config["autoridade"]}, de {_br(abre_o)} a {_br(fecha_o["data"])}, '
                           f'prevista em {_curta(config["prazo"]["fonte"])}.' if fecha_o else
                           f' Cabível: reclamação por omissão, à {config["autoridade"]}, a partir de {_br(abre_o)}; o fim da janela '
                           'atravessa a suspensão e fica sem data até ela terminar.')
            else:
                cabivel = ' O perfil deste ente não prevê reclamação por omissão: consulte o regulamento.'
            avisos.append({'codigo': 'resposta_vencida', 'nivel': 'vencido', 'data': efetivo.isoformat(),
                           'texto': f'Vencido sem resposta registrada: o prazo de {dias} dias, previsto em {norma}, venceu em '
                                    f'{_br(efetivo)}.{cabivel}'})
    # ------------------------------------------------------------------ reclamação por omissão
    omissao, gatilho, indice = perfil.get('omissao'), None, None
    if resposta and tipo_resposta in NEGATIVAS:
        indice, gatilho = 0, ('resposta', ciencia_resposta)
    elif sem_resposta and omissao and not cumprimento and (fecha_r := fim(
            d0 + timedelta(days=omissao['abre_apos']['dias']), omissao['prazo']['dias'])) is not None:
        abre = d0 + timedelta(days=omissao['abre_apos']['dias'])
        fecha = _data(fecha_r['data'])
        datas += [abre, fecha]
        norma = _curta(omissao['prazo']['fonte'])
        recl = _ultimo(eventos, 'reclamacao')
        etapa_r = {'id': 'reclamacao', 'nome': f'Reclamação por omissão ({omissao["autoridade"]})', 'abre': abre.isoformat(), 'fecha': fecha.isoformat(),
                   'norma': norma, **_abre_util(cal, abre)}
        if recl:
            apresentada = _data(recl.get('apresentada_em'), 'Reclamação')
            if recl.get('hora'):
                efetiva = data_base(perfil, cal, {'data': recl['apresentada_em'], 'hora': recl['hora'], 'fuso': recl.get('fuso')})
                apresentada = _data(efetiva['d0']) if efetiva['estado'] == 'calculado' else apresentada
            decide = fim(apresentada, omissao['decide']['dias'])
            etapa_r.update(estado='apresentada', apresentada_em=apresentada.isoformat())
            if decide:
                etapa_r['decisao_vence'] = {**decide, 'norma': _norma(omissao['decide']['fonte'])}
                datas.append(_data(decide['data']))
            if apresentada < abre or apresentada > fecha:
                avisos.append({'codigo': 'reclamacao_fora_da_janela', 'nivel': 'atencao',
                               'texto': f'A reclamação foi apresentada em {_br(apresentada)}, fora da janela de {_br(abre)} a {_br(fecha)}, prevista em {norma}.'})
            decisao = _ultimo(eventos, 'decisao', instancia='reclamacao')
            if decisao:
                etapa_r['decisao'] = {'resultado': decisao['resultado'], 'ciencia_em': decisao.get('ciencia_em')}
                if decisao['resultado'] != 'provido':
                    indice = [i['id'] for i in perfil['instancias']].index(omissao['leva_a'])
                    gatilho = ('reclamacao', _opcional(decisao, 'ciencia_em'))
            elif decide and hoje > _data(decide['data']):
                etapa_r['estado'] = 'prazo_legal_vencido'
                avisos.append({'codigo': 'reclamacao_decisao_vencida', 'nivel': 'vencido',
                               'texto': f'O prazo de {omissao["decide"]["dias"]} dias para decidir a reclamação, previsto em '
                                        f'{_curta(omissao["decide"]["fonte"])}, venceu em {_br(decide["data"])} sem decisão registrada.'})
        elif hoje < abre:
            etapa_r['estado'] = 'a_abrir'
        elif hoje <= fecha:
            etapa_r.update(estado='aberta', dias_restantes=(fecha - hoje).days)
            avisos.append({'codigo': 'janela_reclamacao_aberta', 'nivel': 'atencao' if (fecha - hoje).days <= 1 else 'info', 'data': fecha.isoformat(),
                           'dias': (fecha - hoje).days,
                           'texto': f'A reclamação por omissão está aberta até {_br(fecha)}, conforme {norma}; a resposta ainda não está registrada.'})
        else:
            etapa_r['estado'] = 'perdida'
            avisos.append({'codigo': 'janela_reclamacao_perdida', 'nivel': 'vencido',
                           'texto': f'A janela da reclamação por omissão, de {_br(abre)} a {_br(fecha)}, prevista em {norma}, terminou sem reclamação registrada.'})
        etapas.append(etapa_r)
    # ------------------------------------------------------------------ instâncias de recurso
    instancias = perfil['instancias']
    while indice is not None and indice < len(instancias) and not cumprimento:
        inst = instancias[indice]
        etapa_i, proximo = _instancia(perfil, cal, inst, gatilho, eventos, hoje, datas, avisos)
        etapas.append(etapa_i)
        if proximo is None:
            break
        indice, gatilho = indice + 1, proximo
    # ------------------------------------------------------------------ calendário
    avisos += cal.avisos(datas)
    _marcar_informado(perfil, avisos)
    estado = 'cumprido' if cumprimento else etapas[-1]['estado']
    return {'estado': estado, 'd0': base['d0'], 'etapas': etapas, 'avisos': avisos,
            **({'reencaminhado_para': {'novo_orgao': reencaminhada_a.get('novo_orgao'), 'recebido_em': reencaminhada_a.get('recebido_em')}}
               if reencaminhada_a else {})}


def _instancia(perfil, cal, inst, gatilho, eventos, hoje, datas, avisos):
    """Uma instância de recurso: a janela a partir da ciência, a apresentação e a decisão. Devolve a etapa e o gatilho da
    próxima instância (a ciência da decisão negativa), ou ``None`` se a cadeia termina aqui."""
    origem, ciencia = gatilho
    etapa = {'id': inst['id'], 'nome': inst['nome'], 'norma': _norma(inst['recorrer']['fonte']),
             'prazo_legal': {'recorrer_dias': inst['recorrer']['dias'], 'decidir_dias': (inst.get('decidir') or {}).get('dias')}}
    if inst.get('pratica_declarada'):
        etapa['pratica_declarada'] = {'dias': inst['pratica_declarada']['dias'], 'texto': inst['pratica_declarada']['texto'],
                                      'fonte': inst['pratica_declarada']['fonte']['norma']}
    if origem == 'vencimento':  # a instância anterior não decidiu no prazo: esta já pode ser acionada
        etapa.update(estado='disponivel_por_vencimento', pendente=['ciencia_em'],
                     texto='O prazo da decisão anterior venceu sem decisão registrada: esta instância já pode ser acionada, mas a norma '
                           'não diz de quando conta o prazo sem decisão. Informe a data de ciência quando houver; o prazo não é estimado.')
        return etapa, None
    if ciencia is None:
        etapa.update(estado='pendente_de_data_de_ciencia', pendente=['ciencia_em'],
                     texto='Informe a data de ciência da decisão anterior: sem ela o prazo fica pendente e não é estimado.')
        return etapa, None
    abre = ciencia
    try:
        fecha = _data(fim_do_prazo(perfil, cal, ciencia, inst['recorrer']['dias'])['data'])
    except PrazoSemData as exc:  # a janela atravessa o início da suspensão, ou passa do último ano: sem data
        _registrar_suspensao(avisos, exc, hoje)
        etapa.update(estado='prazo_suspenso' if isinstance(exc, PrazoSuspenso) else 'prazo_sem_data', abre=abre.isoformat(), pendente=[],
                     texto=(f'O prazo para recorrer passa do início da suspensão ({_br(exc.inicio)}), que não tem data de fim: sem data até '
                            'ela terminar.' if isinstance(exc, PrazoSuspenso) else str(exc)))
        datas.append(abre)
        return etapa, None
    datas += [abre, fecha]
    etapa.update(abre=abre.isoformat(), fecha=fecha.isoformat())
    recurso = _ultimo(eventos, 'recurso', instancia=inst['id'])
    decisao = _ultimo(eventos, 'decisao', instancia=inst['id'])
    if not recurso:
        dias = (fecha - hoje).days
        if hoje < abre:
            etapa['estado'] = 'a_abrir'
        elif dias >= 0:
            etapa.update(estado='aberta', dias_restantes=dias)
            avisos.append({'codigo': 'janela_recurso_aberta', 'nivel': 'atencao' if dias <= 1 else 'info', 'instancia': inst['id'],
                           'data': fecha.isoformat(), 'dias': dias,
                           'texto': f'A janela para o recurso a {inst["nome"]} está aberta até {_br(fecha)} '
                                    f'({"último dia" if dias == 0 else "restam " + str(dias) + (" dia" if dias == 1 else " dias")}) '
                                    f'conforme {_curta(inst["recorrer"]["fonte"])}.'})
        else:
            etapa['estado'] = 'perdida'
            orientacao = perfil.get('recurso_perdido') or {'texto': 'Prazo de recurso perdido; consulte o regulamento do ente.'}
            avisos.append({'codigo': 'janela_recurso_perdida', 'nivel': 'vencido', 'instancia': inst['id'], 'data': fecha.isoformat(),
                           'texto': orientacao['texto']})
        return etapa, None
    apresentado = _data(recurso.get('apresentado_em'), 'Recurso')
    if recurso.get('hora'):
        efetiva = data_base(perfil, cal, {'data': recurso['apresentado_em'], 'hora': recurso['hora'], 'fuso': recurso.get('fuso')})
        apresentado = _data(efetiva['d0']) if efetiva['estado'] == 'calculado' else apresentado
    etapa.update(estado='apresentado', apresentado_em=apresentado.isoformat())
    if apresentado > fecha or apresentado < abre:
        avisos.append({'codigo': 'recurso_fora_da_janela', 'nivel': 'atencao', 'instancia': inst['id'],
                       'texto': f'O recurso a {inst["nome"]} consta como apresentado em {_br(apresentado)}, fora da janela de {_br(abre)} a '
                                f'{_br(fecha)}, prevista em {_curta(inst["recorrer"]["fonte"])}. O Vlado não decide se vale.'})
    if inst.get('decidir') is None:  # CMRI: sem data calculável
        autuada = recurso.get('autuada_em')
        etapa['decisao'] = {'estado': 'sem_data_calculavel', 'texto': inst['sem_data']['texto'], 'norma': _norma(inst['sem_data']['fonte']),
                            'autuada_em': autuada, 'pendente': [] if autuada else ['autuada_em']}
        if not autuada:
            etapa['decisao']['texto'] += '. Informe a data de autuação.'
    else:
        base_conta = apresentado
        if inst['decisao_conta_de'] == 'recebimento' and recurso.get('recebido_em'):
            base_conta = _data(recurso['recebido_em'], 'Recebimento do recurso')
        try:
            vence = fim_do_prazo(perfil, cal, base_conta, inst['decidir']['dias'])
        except PrazoSemData as exc:  # o prazo da decisão atravessa o início da suspensão, ou passa do último ano: sem data
            _registrar_suspensao(avisos, exc, hoje)
            vence = None
        if vence:
            datas.append(_data(vence['data']))
            etapa['decisao_vence'] = {**vence, 'norma': _norma(inst['decidir']['fonte'])}
        if vence and decisao is None and hoje > _data(vence['data']):
            etapa['estado'] = 'prazo_legal_vencido'
            avisos.append(_prazo_legal_vencido(inst, _data(vence['data']), hoje, perfil))
            return etapa, ('vencimento', None)  # a seguinte fica disponível pelo vencimento sem decisão
    if decisao:
        etapa['decisao'] = {**etapa.get('decisao', {}), 'resultado': decisao['resultado'], 'ciencia_em': decisao.get('ciencia_em')}
        etapa['estado'] = 'decidido'
        if decisao['resultado'] != 'provido':
            return etapa, ('decisao', _opcional(decisao, 'ciencia_em'))
    return etapa, None
