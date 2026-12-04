"""A equipe de uma redação (``POST /api/equipe-*``) e quem participa de uma apuração (``POST /api/caso-*``).

Contrato de contas, seções 2.5, 5.5, 5.6 e 5.15. O portão (``autorizacao.conferir``) já conferiu, antes de chegar
aqui, que o papel alcança a operação: as ``equipe-*`` são só do dono; nas ``caso-*``, a apuração está ao alcance de
quem pede, o dono em toda apuração da redação e o repórter, para incluir e retirar, só nas que é responsável. Aqui
ficam a lista fechada dos campos e o despacho para ``acesso``, que guarda as regras:

- tudo age só sobre a redação da sessão: a conta de outra redação responde como inexistente;
- só entram numa apuração contas da mesma redação; o responsável é dono ou repórter e não é retirado sem que outro
  seja indicado;
- a redação nunca fica sem dono ativo; o perfil legado ``convidado`` não é atribuído a ninguém;
- promover a dono, mudar o papel de um dono, desativar um dono e remover qualquer pessoa pedem a senha de quem faz
  (campo ``senha``); a senha errada conta para o teto de tentativas;
- o convite (``equipe-convidar``, ``equipe-convite-reenviar``, ``equipe-convite-cancelar``) leva e-mail, papel e
  apurações; convidar como dono pede a senha. A mensagem sai por ``correio``; o link só volta na resposta com o
  transporte ``tela``;
- a recuperação do acesso de outra pessoa (``equipe-recuperar``, ``equipe-recuperar-confirmar``) pede sempre a
  senha e tem sempre duas partes; o link vai à pessoa por e-mail e só aparece na tela na Mesa instalada.

As respostas levam nomes, e-mails e gasto de colegas da própria redação e nada das apurações. Sem modelo; a única
saída para a rede é o e-mail do convite, pelo transporte ``smtp``. Nenhum caminho vem do cliente. Este módulo não lê
o papel de quem chama.
"""
from __future__ import annotations

import sys

import acesso
import correio
import custo
import rotas_documentos

OPERACOES_CASO = ('caso-participantes', 'caso-incluir', 'caso-retirar', 'caso-responsavel')
OPERACOES_EQUIPE = ('equipe-listar', 'equipe-papel', 'equipe-desativar', 'equipe-reativar', 'equipe-remover',
                    'equipe-teto', 'equipe-atividade', 'equipe-convidar', 'equipe-convite-reenviar',
                    'equipe-convite-cancelar', 'equipe-recuperar', 'equipe-recuperar-confirmar')
OPERACOES = (*OPERACOES_CASO, *OPERACOES_EQUIPE)
_CAMPOS = {'caso-participantes': {'caso'}, 'caso-incluir': {'caso', 'conta'}, 'caso-retirar': {'caso', 'conta'},
           'caso-responsavel': {'caso', 'conta'},
           'equipe-listar': set(), 'equipe-papel': {'conta', 'papel', 'senha'}, 'equipe-desativar': {'conta', 'senha'},
           'equipe-reativar': {'conta'}, 'equipe-remover': {'conta', 'senha'}, 'equipe-teto': {'conta', 'teto_brl'},
           'equipe-atividade': {'limite', 'antes'},
           'equipe-convidar': {'email', 'papel', 'casos', 'idioma', 'senha'}, 'equipe-convite-reenviar': {'convite'},
           'equipe-convite-cancelar': {'convite'},
           'equipe-recuperar': {'conta', 'senha'}, 'equipe-recuperar-confirmar': {'recuperacao', 'senha'}}
_ACOES = {'caso-incluir': acesso.incluir_participante, 'caso-retirar': acesso.retirar_participante,
          'caso-responsavel': acesso.definir_responsavel}


def _gasto(root, conta, da_redacao=False):
    """This month's spend of one account in reais, or None when the spend record cannot be read: the team screen
    must still open, to administer people. With `da_redacao`, the newsroom's block instead."""
    try:
        situacao = custo.situacao(root, conta, administrador=da_redacao)
        return {'mes': situacao['mes'], **situacao['organizacao' if da_redacao else 'conta']}
    except (ValueError, OSError, KeyError):
        return None


def _chave_propria(root, conta, da_redacao=False):
    """P40 (Viga, with this file's owner's consent): what the newsroom's own key paid this month, in reais, apart
    from the service's quota; None when the spend record cannot be read (the team screen still opens)."""
    try:
        return custo.gasto_chave_propria_brl(root, conta, da_redacao=da_redacao)
    except (ValueError, OSError, KeyError):
        return None


def _chave_propria_estimada(root, conta, da_redacao=False):
    """P94: whether that sum holds the estimate of a call cut mid-stream; False when the spend record cannot be read
    (the sum is then None)."""
    try:
        return custo.chave_propria_com_estimativa(root, conta, da_redacao=da_redacao)
    except (ValueError, OSError, KeyError):
        return False


def _tem_chave_propria(root, redacao, modo):
    """equipe-listar.chave_propria (Viga, with this file's owner's consent): whether the newsroom of the session has
    its own AI key saved now; presence only. False outside the piloto, where it never counts (P3c), without reading
    the keys file; None when that file cannot be read, and the team screen still opens."""
    if modo != 'piloto':
        return False
    try:
        return custo.redacao_tem_chave_propria(root, redacao)
    except (ValueError, OSError):
        return None


def _listar(root, redacao, principal, gasto_da_redacao, modo=None):
    resposta = acesso.equipe(root, redacao)
    resposta['chave_propria'] = _tem_chave_propria(root, redacao, modo)  # the session's newsroom, never the body's
    for pessoa in resposta['pessoas']:
        pessoa['gasto'] = _gasto(root, pessoa['id'])
        pessoa['gasto_chave_propria_brl'] = _chave_propria(root, pessoa['id'])  # apart: the 5 keys of 'gasto' stay
        if _chave_propria_estimada(root, pessoa['id']):  # only when it does: 'gasto' says its own (inclui_estimativa)
            pessoa['gasto_chave_propria_inclui_estimativa'] = True
    # The newsroom's spend only when the cost module counts it by newsroom: a number that adds newsrooms never goes.
    resposta['gasto'] = _gasto(root, principal['conta'], da_redacao=True) if gasto_da_redacao else None
    resposta['gasto_chave_propria_brl'] = (_chave_propria(root, principal['conta'], da_redacao=True)
                                           if gasto_da_redacao else None)
    if gasto_da_redacao and _chave_propria_estimada(root, principal['conta'], da_redacao=True):
        resposta['gasto_chave_propria_inclui_estimativa'] = True
    return resposta


def _convite(root, operation, data, redacao, quem, ip, origem):
    """Invitations (contrato de contas, 8.1). The store decides and keeps only the hash of the token; the message
    leaves from here, after the transaction. The link goes back in the answer only with the transport ``tela``
    (nothing is sent: who invited hands it over). No answer says whether the e-mail has an account elsewhere."""
    if operation == 'equipe-convite-cancelar':
        return {'convite': acesso.cancelar_convite(root, redacao, quem, data.get('convite'))}
    if operation == 'equipe-convidar':
        convite, token, contexto = acesso.convidar(root, redacao, quem, data.get('email'), data.get('papel'),
                                                   data.get('casos') or [], data.get('idioma'), data.get('senha'), ip)
    else:
        convite, token, contexto = acesso.reenviar_convite(root, redacao, quem, data.get('convite'))
    link = f'{(origem or "").rstrip("/")}/aceitar/{token}'
    try:
        usado = correio.enviar('convite_sem_efeito' if contexto['sem_efeito'] else 'convite', convite['email'],
                               convite['idioma'], {'redacao': contexto['redacao'], 'convidado_por': contexto['convidado_por'],
                                                   'papel': convite['papel'], 'validade': convite['expira_em'][:10],
                                                   'link': link, 'origem': origem}, conta=quem)
        envio = 'tela' if usado == 'tela' else 'enviado'
    except (correio.FalhaDeEnvio, correio.ErroDeCorreio):
        envio = 'falha'  # the dono sees it in the list and sends it again
    acesso.registrar_envio(root, convite['id'], envio)
    return {'convite': {**convite, 'envio': envio}, **({'link': link} if envio == 'tela' else {})}


def com_envio():
    """Whether messages really leave (any transport but ``tela``); a wrong mail configuration reads as no."""
    try:
        return correio.transporte() != 'tela'
    except ValueError:
        return False


def _recuperacao(root, operation, data, redacao, quem, ip, origem, modo):
    """Recovery of another person's access (contrato de contas, 8.2): always two parties and the password of who
    acts. The link goes to the person by e-mail; it is shown on the screen only in the installed Mesa
    (``local-contas``), never in the hosted service, whatever the transport."""
    contexto = {'com_envio': com_envio(), 'na_tela': modo == 'local-contas'}
    if operation == 'equipe-recuperar':
        feito = acesso.pedir_recuperacao(root, redacao, quem, data.get('conta'), data.get('senha'), ip, **contexto)
        if feito['estado'] == 'aguardando_confirmacao':
            return feito
    else:
        feito = acesso.confirmar_recuperacao(root, redacao, quem, data.get('recuperacao'), data.get('senha'), ip, **contexto)
    pessoa, link = feito['destinatario'], f'{(origem or "").rstrip("/")}/redefinir/{feito["token"]}'
    if not feito['por_email']:
        if modo != 'local-contas':  # the store already refuses it; the hosted service never hands a link over
            raise acesso.SoPeloOperador(acesso.SO_PELO_OPERADOR)
        return {'estado': 'confirmada', 'conta': pessoa['id'], 'link': link}
    try:
        correio.enviar('recuperacao', pessoa['email'], pessoa['idioma'],
                       {'link': link, 'origem': origem, 'horas': acesso.RECUPERACAO_HORAS}, conta=pessoa['id'])
        envio = 'enviado'
    except (correio.FalhaDeEnvio, correio.ErroDeCorreio):
        envio = 'falha'  # the dono sees it and asks again in a few minutes
    return {'estado': 'enviada', 'conta': pessoa['id'], 'envio': envio}


def executar(root, operation, data, principal, ip=None, parar=None, gasto_da_redacao=False, origem=None, modo=None,
             gerenciador=None, parar_e_esperar=None):
    """``principal`` é a conta da sessão: dele vêm a redação e quem faz, nunca do corpo do pedido. ``parar`` é
    chamado com o id de uma conta desativada ou removida, para o servidor parar as execuções dela em curso.
    ``origem`` é o endereço da própria instalação, para o link do convite. ``gerenciador`` (o das conversas) e
    ``parar_e_esperar`` vão à remoção da conta, para os arquivos do exemplo dela (``acesso.remover``)."""
    if operation not in OPERACOES or not isinstance(data, dict):
        raise ValueError('Operação de equipe desconhecida.')
    if set(data) - _CAMPOS[operation]:
        raise ValueError('Campos inválidos no pedido de equipe.')
    redacao = (principal.get('organizacao') or {}).get('id')
    quem = principal.get('conta')
    if not redacao or not quem:
        raise ValueError('Contas só existem nos modos com login.')
    if operation == 'caso-participantes':
        return acesso.participantes(root, data.get('caso'), redacao)
    if operation in _ACOES:
        resultado = _ACOES[operation](root, data.get('caso'), data.get('conta'), quem, redacao)
        if operation == 'caso-retirar' and parar is not None:
            # Who was taken out of a case must not keep spending the API on it in the background.
            parar(data['conta'], tuple(acesso.alcance(root, data['conta'])[0]))
        return resultado
    if operation == 'equipe-listar':
        return _listar(root, redacao, principal, gasto_da_redacao, modo)
    if operation == 'equipe-atividade':
        return acesso.atividade(root, redacao, data.get('limite', 50), data.get('antes'))
    if 'convi' in operation:
        return _convite(root, operation, data, redacao, quem, ip, origem)
    if 'recuperar' in operation:
        return _recuperacao(root, operation, data, redacao, quem, ip, origem, modo)
    alvo = data.get('conta')
    if operation == 'equipe-teto':
        if 'teto_brl' not in data:
            raise ValueError(acesso.TETO_INVALIDO)
        padrao = custo.ler_orcamento(root)['mensal_organizacao_brl']  # the installation's, where the newsroom has none
        resultado = acesso.definir_teto(root, redacao, quem, data['teto_brl'], alvo, teto_padrao=padrao)
        return {'conta': resultado} if alvo is not None else {'redacao': resultado}
    if operation == 'equipe-papel':
        return {'conta': acesso.mudar_papel(root, alvo, data.get('papel'), quem, redacao, data.get('senha'), ip)}
    if operation == 'equipe-reativar':
        return {'conta': acesso.reativar(root, alvo, por=quem, organizacao=redacao)}
    if operation == 'equipe-desativar':
        registro = acesso.desativar(root, alvo, por=quem, organizacao=redacao, confirmar=True, senha=data.get('senha'), ip=ip)
    else:
        registro = acesso.remover(root, alvo, quem, redacao, data.get('senha'), ip, gerenciador=gerenciador,
                                  parar_e_esperar=parar_e_esperar)
        try:  # the same effect as `conta-excluir`: the confirmations of the notice of secrecy go too
            rotas_documentos.apagar_confirmacoes_da_conta(root, alvo)
        except (OSError, ValueError) as exc:
            print(f'Remoção de conta: as confirmações do aviso de sigilo ficaram ({type(exc).__name__}).',
                  file=sys.stderr, flush=True)
    if parar is not None:
        parar(registro['id'], ())
    return {'conta': registro}

