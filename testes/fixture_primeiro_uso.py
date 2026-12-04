"""Quem já passou pelo primeiro uso, para os testes de navegador que não são sobre ele.

Numa raiz nova a conta nunca viu o tour e não tem exemplo (``primeiro-uso-estado``: ``tour: null``, ``ausente``). A tela então
monta a apuração de exemplo em segundo plano, passa o contexto a ela e abre o tour, que navega pela Mesa (Onda 4, item 8;
``CONTRATO_PRIMEIRO_USO``). Um teste de outra coisa que abra um navegador numa raiz nova grava antes o estado de quem
pulou o tour e removeu o exemplo: nada é montado nem trocado sob os pés do roteiro, e nenhuma montagem segue gravando na
pasta quando o teste a apaga. O primeiro uso em si é de ``test_primeiro_uso_navegador``.
"""
import exemplo
import rotas_primeiro_uso


def ja_passou(root, *contas):
    """Marca cada conta (no modo local, sem contas, a conta ``local``) como quem pulou o tour e removeu o exemplo."""
    for conta in contas or (rotas_primeiro_uso.CONTA_LOCAL,):
        exemplo.anotar(root, conta, tour='pulado', removido=True)
