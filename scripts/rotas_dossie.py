"""Operações da Mesa para o dossiê de verificação (``POST /api/publicacao-*`` e, nas próximas entregas, as do dossiê).

Cada operação chega depois de o servidor conferir sessão, CSRF, origem e papel. Todas resolvem pela apuração (``caso``), como manda a matriz:
leitura para quem lê (dono, editor, repórter e leitor), escrita para quem trabalha (dono, editor e repórter). Aqui ficam só a lista branca dos
campos e o despacho; as regras estão nos módulos (``publicacao.py``: a matéria como foi publicada, R-DOS-2; ``origens.py``: de onde veio cada documento, R-DOS-1; ``ocr_conferido.py``: o OCR conferido por trecho, R-DOS-6; ``outro_lado.py``: o outro lado estruturado, R-DOS-5; ``dossie.py``: o modelo do dossiê; ``dossies.py``: as gerações). Nada aqui chama modelo ou rede,
e nenhum caminho vem do cliente.
"""
from rotas_evidencia import _caso
import dossie
import dossie_tarjas
import dossies
import ocr_conferido
import origens
import outro_lado
import publicacao

LEITURA = ('publicacao-listar', 'publicacao-ver', 'origem-listar', 'ocr-listar', 'outro-lado-listar', 'dossie-resumo', 'dossie-geracoes',
           'dossie-tarjas', 'dossie-entregas')
SALVAR = ('publicacao-registrar', 'publicacao-corrigir', 'origem-registrar', 'ocr-conferir', 'outro-lado-registrar', 'dossie-gerar-interno',
          'dossie-tarja', 'dossie-gerar-entrega')
# Resposta com arquivo (o pacote, o JSON ou o PDF de uma geração): servida por ``rotas_downloads``, com o hash conferido contra o do registro.
BAIXAR = ('dossie-baixar', 'dossie-baixar-entrega')
VERSAO_DO_DOWNLOAD = {'dossie-baixar': 'interno', 'dossie-baixar-entrega': 'entrega'}
OPERACOES = LEITURA + SALVAR + BAIXAR
# Pedidos que levam o texto inteiro da matéria publicada (até ``redacao.LIMITE_TEXTO`` caracteres): o servidor aceita o corpo maior, como nos
# textos da conferência da redação (``rotas_redacao.LIMITE_CORPO_TEXTO``).
TEXTO = ('publicacao-registrar', 'publicacao-corrigir')
_CAMPOS = {'publicacao-listar': {'caso'}, 'publicacao-ver': {'caso', 'id'}, 'origem-listar': {'caso'}, 'ocr-listar': {'caso'}, 'outro-lado-listar': {'caso', 'afirmacao'}, 'dossie-resumo': {'caso', 'texto_id'}, 'dossie-geracoes': {'caso', 'texto_id'},
           'dossie-tarjas': {'caso', 'texto_id'}, 'dossie-entregas': {'caso', 'texto_id'}}
_SALVAR = {'publicacao-registrar': publicacao.registrar, 'publicacao-corrigir': publicacao.corrigir}


def planejar_recortes(root, data, casos=None) -> list[dict]:
    """Os recortes do original que ``dossie-gerar-interno`` vai pedir ao processo isolado, planejados do estado salvo (**só lê**: o servidor a chama
    sob a trava compartilhada e a solta antes de pedir). Vazio onde não há recortador (a Mesa congelada do Windows) ou se o pedido está errado: a
    própria operação, depois, diz o que há de errado."""
    try:
        if dossies._recortador_padrao() is None or not isinstance(data, dict):
            return []
        case = _caso(root, data.get('caso'), casos)
        return dossies.planejar_recortes(root, case, dossie.montar(root, case, data.get('texto_id')))
    except ValueError:
        return []


def aquecer_recortes(pedidos) -> int:
    """Pede os recortes ao processo isolado (cerca de meio segundo cada) **sem trava nenhuma**; a geração, depois, os encontra prontos e só grava."""
    return dossies.aquecer_recortes(pedidos, dossies._recortador_padrao())


def executar(root, operation, data, conta=None, casos=None):
    """Despacha uma operação. ``casos`` é None para o operador do modo local (todas as apurações)."""
    if operation not in OPERACOES or not isinstance(data, dict):
        raise ValueError('Operação do dossiê desconhecida.')
    case = _caso(root, data.get('caso'), casos)
    if operation == 'origem-registrar':
        return origens.detalhe(root, case, origens.registrar(root, data, conta)['id'])
    if operation == 'outro-lado-registrar':
        return outro_lado.detalhe(root, case, outro_lado.registrar(root, data, conta)['id'])
    if operation == 'dossie-gerar-interno':
        # Os recortes já foram pedidos fora das travas (``planejar_recortes`` e ``aquecer_recortes``, no servidor): aqui, com a trava exclusiva, só se usa o pronto.
        return dossies.gerar_interno(root, data, conta, recortador='so_o_pronto')
    if operation == 'dossie-gerar-entrega':
        return dossies.gerar_entrega(root, data, conta)
    if operation == 'dossie-tarja':
        return dossie_tarjas.registrar(root, data, lambda: dossie.montar(root, case, data.get('texto_id')), conta)
    if operation in BAIXAR:
        raise ValueError('O arquivo do dossiê é uma resposta de download.')
    if operation == 'ocr-conferir':
        return ocr_conferido.detalhe(root, case, ocr_conferido.conferir(root, data, conta)['id'])
    if operation in _SALVAR:
        registro = _SALVAR[operation](root, data, conta)
        return publicacao.detalhe(root, case, registro['id'])
    if set(data) - _CAMPOS[operation]:
        raise ValueError('Campos inválidos no pedido do dossiê.')
    if operation == 'origem-listar':
        return origens.listar(root, case)
    if operation == 'ocr-listar':
        return ocr_conferido.listar(root, case)
    if operation == 'dossie-geracoes':
        return dossies.listar(root, case, data.get('texto_id'), 'interno')
    if operation == 'dossie-entregas':
        return dossies.listar(root, case, data.get('texto_id'), 'entrega')
    if operation == 'dossie-tarjas':
        return dossie_tarjas.listar(root, case, data.get('texto_id'), dossie.montar(root, case, data.get('texto_id')))
    if operation == 'dossie-resumo':
        return dossie.resumo(root, case, data.get('texto_id'))
    if operation == 'outro-lado-listar':
        return outro_lado.listar(root, case, data.get('afirmacao'))
    if operation == 'publicacao-listar':
        return publicacao.listar(root, case)
    return publicacao.detalhe(root, case, data.get('id'))
