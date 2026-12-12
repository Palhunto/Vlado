"""Operações da Mesa para o dossiê de verificação (``POST /api/publicacao-*`` e, nas próximas entregas, as do dossiê).

Cada operação chega depois de o servidor conferir sessão, CSRF, origem e papel. Todas resolvem pela apuração (``caso``), como manda a matriz:
leitura para quem lê (dono, editor, repórter e leitor), escrita para quem trabalha (dono, editor e repórter). Aqui ficam só a lista branca dos
campos e o despacho; as regras estão nos módulos (``publicacao.py``: a matéria como foi publicada, R-DOS-2; ``origens.py``: de onde veio cada documento, R-DOS-1; ``ocr_conferido.py``: o OCR conferido por trecho, R-DOS-6; ``outro_lado.py``: o outro lado estruturado, R-DOS-5; ``dossie.py``: o modelo do dossiê; ``dossies.py``: as gerações). Nada aqui chama modelo ou rede,
e nenhum caminho vem do cliente.
"""
import logging
import threading

import comum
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


log = logging.getLogger('vlado.rotas_dossie')

# As gerações que o servidor faz em três passos, cada um com a sua trava (``gerar``): a versão de cada operação.
GERAR = {'dossie-gerar-interno': 'interno', 'dossie-gerar-entrega': 'entrega'}
TENTATIVAS_DE_GERAR = 3
# Preparos ao mesmo tempo neste processo (nota da Coruja sobre a c0af8f62): sem trava, nada mais os limitava, e cada um escreve até 512 MB na pasta
# de preparo e monta o PDF na memória. Passado o teto, a geração é recusada na hora, com a frase abaixo; nada é planejado de novo nem fica no disco.
PREPAROS_SIMULTANEOS = 2
_VAGAS_DE_PREPARO = threading.BoundedSemaphore(PREPAROS_SIMULTANEOS)
# The memo where indice_sqlite._conexao keeps the request's connections (the test ties the name to it).
CONEXOES_DO_INDICE = 'indice_conexoes'
MESA_OCUPADA = ('Outras gerações do dossiê estão sendo preparadas nesta Mesa agora. Nada foi gerado; tente de novo em alguns minutos.')


def gerar(root, operation, data, conta, casos, trava):
    """``dossie-gerar-interno`` e ``dossie-gerar-entrega`` pelo servidor (ordem do Maestro, 04/12/2026; os passos são os de ``dossies``, do Prumo).
    Antes, a geração inteira (a leitura dos originais, os recortes, o PDF e o ZIP de até 512 MB) corria sob a trava exclusiva da Mesa. Agora:

    - ``planejar`` sob a trava compartilhada (``trava.leitura()``), que só espera uma escrita em curso: confere o pedido e o alcance da conta,
      monta o modelo e diz o que gravar, ou devolve a geração que já existe;
    - ``preparar`` sem trava nenhuma: recortes no processo isolado, PDF e ZIP na pasta de preparo, conferidos pedaço a pedaço;
    - ``gravar`` sob a trava exclusiva (``with trava``), dentro do preparo: confere que nada mudou, renomeia a pasta e salva o registro.

    No máximo ``PREPAROS_SIMULTANEOS`` gerações ao mesmo tempo; com o teto cheio, ``MESA_OCUPADA`` na hora, antes de planejar (N3 da Coruja sobre a
    d1bddebb: antes, a recusa vinha depois de um plano inteiro). A vaga vale para as tentativas todas. Com o teto cheio, até a repetição de uma geração
    já feita é recusada: tentar de novo depois a devolve. A pasta de preparo que uma queda deixa (``casos/<caso>/dossies/.preparacao_<32 hex>``)
    sai na partida seguinte (``trava_cadastro.recuperar``).

    Se a apuração mudou no meio (``GeracaoDesatualizada``, do ``preparar`` ou do ``gravar``), nada foi gravado e o laço planeja de novo, até
    ``TENTATIVAS_DE_GERAR`` vezes; depois, ``MUDOU_DURANTE_A_GERACAO``. Cada tentativa é um ``comum.pedido`` só seu: o hash de cada original, lido
    no ``planejar``, fica guardado pela identidade do arquivo, e o ``gravar`` não relê os originais sob a trava exclusiva (P52); a tentativa
    seguinte confere tudo de novo. A apuração apagada no meio cai, na tentativa seguinte, na recusa de sempre do ``planejar``.

    Ao sair da trava compartilhada, as conexões que o pedido abriu no índice da rodada fecham (``comum.fechar_agora``), e o ``gravar`` abre de novo
    se precisar: no Windows, a conexão aberta durante o preparo recusava o apagamento definitivo daquela apuração com «arquivo em uso», e o
    programa era a própria Mesa (N1 da Coruja sobre a d1bddebb).

    Limite (N2 da Coruja sobre a d1bddebb): o pedido dura o preparo. Os hashes de originais e derivados são conferidos pela identidade do arquivo,
    mas a conferência de cada evidência contra a rodada congelada (``registros_achados``) fica guardada no pedido sem identidade: o ``gravar``
    confia no que o ``planejar`` conferiu. A rodada congelada não muda depois de fechada; o que muda no meio (a apuração, um original, a fonte
    protegida) o ``gravar`` vê pela ``GeracaoDesatualizada``. A abertura do índice não fica mais guardada através do preparo (acima)."""
    if not isinstance(data, dict):
        raise ValueError('Operação do dossiê desconhecida.')
    versao = GERAR[operation]
    if not _VAGAS_DE_PREPARO.acquire(blocking=False):
        raise ValueError(MESA_OCUPADA)
    try:
        for tentativa in range(1, TENTATIVAS_DE_GERAR + 1):
            with comum.pedido(novo=True):
                try:
                    with trava.leitura():
                        _caso(root, data.get('caso'), casos)  # the account's reach, checked again under the lock (as in executar)
                        plano = dossies.planejar(root, data, conta, versao)
                    comum.fechar_agora(CONEXOES_DO_INDICE)  # nothing of the round's index stays open through the preparation (N1)
                    if 'feita' in plano:
                        return plano['feita']
                    with dossies.preparar(root, plano) as preparado:
                        with trava:
                            return dossies.gravar(root, preparado, conta)
                except dossies.GeracaoDesatualizada as exc:
                    log.warning('Rota %s: a apuração mudou durante a geração do dossiê (tentativa %d de %d): %s', operation, tentativa,
                                TENTATIVAS_DE_GERAR, comum.descrever_excecao(exc))
        raise ValueError(dossies.MUDOU_DURANTE_A_GERACAO)
    finally:
        _VAGAS_DE_PREPARO.release()  # after the preparation folder is gone (the end of the with)


def planejar_recortes(root, data, casos=None) -> list[dict]:
    """Os recortes do original que ``dossie-gerar-interno`` vai pedir ao processo isolado, planejados do estado salvo (**só lê**). O servidor não a
    chama mais desde ``gerar`` (o ``preparar`` recorta sem trava); fica para os testes que a usam, e sai com eles. Vazio onde não há recortador (a Mesa congelada do Windows) ou se o pedido está errado: a
    própria operação, depois, diz o que há de errado."""
    try:
        if dossies._recortador_padrao() is None or not isinstance(data, dict):
            return []
        case = _caso(root, data.get('caso'), casos)
        return dossies.planejar_recortes(root, case, dossie.montar(root, case, data.get('texto_id')))
    except ValueError:
        return []


def aquecer_recortes(pedidos) -> int:
    """Pede os recortes ao processo isolado (cerca de meio segundo cada) **sem trava nenhuma**; a geração, depois, os encontra prontos e só grava. Como
    ``planejar_recortes``: o servidor não a chama mais desde ``gerar``; fica para os testes que a usam."""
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
        # Fora do servidor (testes, linha de comando), os três passos de uma vez, só com o recorte pronto. O servidor gera por ``gerar``, cada passo com a sua trava.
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
