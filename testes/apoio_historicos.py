"""Apoio dos testes de adulteração de histórico (P66, item F): um «histórico» de cada mecanismo que guarda eventos encadeados.

Cada construtor recebe o número de eventos (1 ou 2) e devolve um ``Historico`` montado **só com as funções do produto** (nunca
escrevendo evento à mão), ou ``None`` quando o mecanismo não admite aquele número de eventos. Quem usa o ``Historico`` chama ``limpar()``.
"""
from collections import namedtuple
import json
from pathlib import Path
import sys

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
sys.path.insert(0, str(RAIZ / 'testes'))

# nome        rótulo do mecanismo (ex.: 'origens')
# root        raiz de dados (Path); caso: id da apuração
# pasta       pasta do registro: os eventos são os ``*.json`` dela, em ordem do nome (NNNNNNNN_<rid>.json)
# ler         () -> 'ok' | 'divergente' | 'ausente': chama a leitura real do mecanismo (detalhe) e classifica a recusa
#             'divergente' = recusou por histórico divergente; 'ausente' = «registro não encontrado»; outra falha sobe
# trocar      (bytes do evento) -> bytes de um evento DIFERENTE mas ainda VÁLIDO para o mecanismo (mesmas chaves, campo livre
#             trocado, JSON bem formado, mesma ordem de chaves): é o que uma mão externa escreveria sem quebrar nada
# limpar      () -> None: desfaz o ambiente temporário
Historico = namedtuple('Historico', 'nome root caso pasta ler trocar limpar')

QUANDO = {'data': '2026-11-12', 'hora': '10:05', 'fuso': 'America/Sao_Paulo'}


def eventos_da(pasta):
    return sorted(Path(pasta).glob('*.json'))


def trocar_campo_livre(nome_do_campo, valor, onde='estado'):
    """Construtor de ``trocar``: reescreve um campo livre (por padrão dentro de ``estado``, ou na raiz do evento com onde=None)."""
    def trocar(conteudo):
        dados = json.loads(conteudo.decode('utf-8'))
        (dados if onde is None else dados[onde])[nome_do_campo] = valor
        return json.dumps(dados, ensure_ascii=False, sort_keys=True).encode('utf-8')
    return trocar


def trocar_observacao(conteudo):
    """O campo ``observacao`` do evento (texto livre, até 5000, validado só por tamanho) das coleções de ``evidencias.Colecao``."""
    return trocar_campo_livre('observacao', 'observação reescrita por mão externa', onde=None)(conteudo)


CONSTRUTORES = {}  # nome -> construir(eventos); preenchido pelos módulos apoio_historicos_colecoes e apoio_historicos_extra


def construtor(nome):
    def registrar(funcao):
        CONSTRUTORES[nome] = funcao
        return funcao
    return registrar
