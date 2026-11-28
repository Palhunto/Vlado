"""Operações da Mesa para o dossiê de verificação (``POST /api/publicacao-*`` e, nas próximas entregas, as do dossiê).

Cada operação chega depois de o servidor conferir sessão, CSRF, origem e papel. Todas resolvem pela apuração (``caso``), como manda a matriz:
leitura para quem lê (dono, editor, repórter e leitor), escrita para quem trabalha (dono, editor e repórter). Aqui ficam só a lista branca dos
campos e o despacho; as regras estão nos módulos (``publicacao.py``: a matéria como foi publicada, R-DOS-2; ``origens.py``: de onde veio cada documento, R-DOS-1; ``ocr_conferido.py``: o OCR conferido por trecho, R-DOS-6). Nada aqui chama modelo ou rede,
e nenhum caminho vem do cliente.
"""
from rotas_evidencia import _caso
import ocr_conferido
import origens
import publicacao

LEITURA = ('publicacao-listar', 'publicacao-ver', 'origem-listar', 'ocr-listar')
SALVAR = ('publicacao-registrar', 'publicacao-corrigir', 'origem-registrar', 'ocr-conferir')
OPERACOES = LEITURA + SALVAR
# Pedidos que levam o texto inteiro da matéria publicada (até ``redacao.LIMITE_TEXTO`` caracteres): o servidor aceita o corpo maior, como nos
# textos da conferência da redação (``rotas_redacao.LIMITE_CORPO_TEXTO``).
TEXTO = ('publicacao-registrar', 'publicacao-corrigir')
_CAMPOS = {'publicacao-listar': {'caso'}, 'publicacao-ver': {'caso', 'id'}, 'origem-listar': {'caso'}, 'ocr-listar': {'caso'}}
_SALVAR = {'publicacao-registrar': publicacao.registrar, 'publicacao-corrigir': publicacao.corrigir}


def executar(root, operation, data, conta=None, casos=None):
    """Despacha uma operação. ``casos`` é None para o operador do modo local (todas as apurações)."""
    if operation not in OPERACOES or not isinstance(data, dict):
        raise ValueError('Operação do dossiê desconhecida.')
    case = _caso(root, data.get('caso'), casos)
    if operation == 'origem-registrar':
        return origens.detalhe(root, case, origens.registrar(root, data, conta)['id'])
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
    if operation == 'publicacao-listar':
        return publicacao.listar(root, case)
    return publicacao.detalhe(root, case, data.get('id'))
