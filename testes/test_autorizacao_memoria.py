"""A autorização lê da memória do gerenciador a conversa carregada nele (item (c) da Viga, pedido do Maestro).

O gerenciador das conversas regrava conversa.json com a trava dele presa e, no Windows, quem lê o arquivo nesse instante
segura a troca (medida da Viga: com 8 leitores, cada gravação levava 5 s e 28 de 30 falhavam). O portão
(autorizacao._conversa) era o leitor mais frequente, um a cada pedido. Com a conversa carregada no gerenciador, ele lê agora
da memória dele, sem abrir o arquivo; do disco, só a que não está carregada.

A decisão é a mesma pelos dois caminhos: cada papel, cada operação que recebe uma conversa e cada conversa (da equipe, de
autor restrito, de outra redação, inexistente, malformada), com a apuração dela no pedido, com a de outra e sem nenhuma, dá o
mesmo acesso ou a mesma recusa, com o mesmo código e o mesmo motivo. Sem modelo e sem rede: o gerenciador do quadro não sobe o
servidor da IA, e o do servidor usa o falso dos testes de integração.
"""
from pathlib import Path
import shutil
import sys
import unittest
import uuid
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autorizacao  # noqa: E402
import codex_apuracao  # noqa: E402
from codex_apuracao import Conversas  # noqa: E402
from comum import escrever_json  # noqa: E402
from agente_fluxo_fixture import encerrar_gerenciador  # noqa: E402
from test_acesso import DuasRedacoes  # noqa: E402
import test_autorizacao as portao_http  # noqa: E402  (módulo: os TestCase dele não são coletados de novo aqui)

MODO = 'local-contas'
# Toda operação cujo resolvedor recebe uma conversa, lida da matriz: a que entrar depois entra no quadro sozinha.
OPERACOES = sorted(nome for nome, regra in autorizacao._REGRAS.items() if 'conversa' in regra.resolvedor)
LOGINS = ('dona.a', 'editor.a', 'rep.a', 'rep2.a', 'leitor.a', 'convidada.a', 'dono.b', 'rep.b')


def sem_servidor_da_ia(root, callback):
    raise AssertionError('Este teste não sobe o servidor da IA.')


class MemoriaEDiscoTest(DuasRedacoes):
    """O portão sem o servidor: o mesmo pedido, uma vez com o gerenciador (a memória) e outra sem ele (o disco)."""

    def setUp(self):
        super().setUp()
        self.pessoa('Editor A', 'editor.a', 'editor', self.a, casos=['caso_a'])
        self.pessoa('Rep Dois A', 'rep2.a', 'reporter', self.a, casos=['caso_a'])  # participa, mas não responde por caso_a
        self.leitor_a = self.pessoa('Leitor A', 'leitor.a', 'leitor', self.a, casos=['caso_a'])
        self.convidada_a = self.pessoa('Convidada A', 'convidada.a', 'convidado', self.a, casos=['caso_a'])
        self.principais = {login: self.principal(login) for login in LOGINS}
        self.manager = Conversas(self.root, sem_servidor_da_ia)
        self.addCleanup(encerrar_gerenciador, self.manager)
        self.conversas = {'equipe_a': self.escrever('caso_a', None), 'do_leitor_a': self.escrever('caso_a', self.leitor_a),
                          'da_convidada_a': self.escrever('caso_a', self.convidada_a), 'equipe_b': self.escrever('caso_b', None)}
        for identificador in self.conversas.values():
            self.manager._get(identificador)  # carregada, como fica a que alguém abriu ou criou
        self.fora = {'inexistente': uuid.uuid4().hex, 'malformada': '../' + uuid.uuid4().hex[:8]}
        self.caso_de = {'equipe_a': 'caso_a', 'do_leitor_a': 'caso_a', 'da_convidada_a': 'caso_a', 'equipe_b': 'caso_b',
                        'inexistente': 'caso_a', 'malformada': 'caso_a'}

    def escrever(self, caso, dono):
        """Uma conversa parada, gravada como o gerenciador a grava (só a identidade; nenhuma resposta)."""
        identificador = uuid.uuid4().hex
        pasta = self.root / 'conversas' / identificador
        (pasta / 'workspace').mkdir(parents=True)
        escrever_json(pasta / 'conversa.json', {
            'id': identificador, 'caso': caso, 'titulo': f'Conversa sintética de {caso}', 'corpus_id': f'{caso}_v1',
            'criada_em_utc': '2026-12-04T10:00:00+00:00', 'estado': 'pronto', 'thread_id': None, 'rodadas': [],
            'turn_id': None, 'modelo': None, 'dono': dono, 'politica': 'read-only; on-request; sem web/conectores/shell'})
        return identificador

    def pedidos(self):
        """(conversa, operação, dados): cada operação com cada conversa; a que recebe a apuração, com a da conversa, com a
        de outra e sem nenhuma."""
        for nome_da_regra in OPERACOES:
            operacao, regra = nome_da_regra.split('#')[0], autorizacao._REGRAS[nome_da_regra]
            for nome, identificador in {**self.conversas, **self.fora}.items():
                base = {'conversa': identificador, **({'tipo': 'conversa'} if operacao == 'excluir' else {})}
                if 'caso' not in regra.resolvedor:
                    yield nome, operacao, base
                    continue
                outra = 'caso_b' if self.caso_de[nome] == 'caso_a' else 'caso_a'
                for dados in ({**base, 'caso': self.caso_de[nome]}, {**base, 'caso': outra}, base):
                    yield nome, operacao, dados

    def desfecho(self, login, operacao, dados, conversas):
        """O que o portão decide, inteiro: o acesso concedido, ou a recusa com status, corpo, código e motivo."""
        try:
            concedido = autorizacao.conferir(self.root, MODO, self.principais[login], operacao, dict(dados),
                                             conversas=conversas)
        except autorizacao.Recusa as recusa:
            return 'recusa', recusa.status, recusa.corpo, recusa.codigo, recusa.motivo
        except ValueError as erro:
            return 'erro', str(erro)
        return ('acesso', *concedido)

    def test_a_memoria_e_o_disco_decidem_igual(self):
        original, lidas, vistos = codex_apuracao.ler_conversa, [], set()

        def espiar(pasta):
            lidas.append(Path(pasta).name)
            return original(pasta)

        for nome, operacao, dados in self.pedidos():
            for login in LOGINS:
                do_disco = self.desfecho(login, operacao, dados, None)
                with mock.patch.object(codex_apuracao, 'ler_conversa', espiar):
                    da_memoria = self.desfecho(login, operacao, dados, self.manager)
                with self.subTest(conversa=nome, operacao=operacao, dados=dados, login=login):
                    self.assertEqual(da_memoria, do_disco)
                vistos.add(do_disco[3] if do_disco[0] == 'recusa' else do_disco[0])
        # Com o gerenciador, o portão só foi ao disco pela que não está na memória (a malformada nem chega a ser lida).
        self.assertEqual(set(lidas), {self.fora['inexistente']})
        # O quadro não é vazio: há acesso, e as recusas que dependem da conversa e do papel.
        self.assertLessEqual({'acesso', 'conversa_indisponivel', 'operacao_proibida', 'caso_indisponivel'}, vistos)

    def test_a_carregada_nao_depende_do_arquivo(self):
        """O que muda, e é o pedido: carregada, a conversa não é aberta no disco. Negado o arquivo por mais tempo que as novas
        tentativas da leitura (a troca do gerenciador presa por outros leitores), do disco o pedido seria recusado."""
        conversa = {'conversa': self.conversas['equipe_a']}
        with mock.patch.object(codex_apuracao, 'ler_conversa', side_effect=PermissionError(13, 'Permission denied')) as leitura:
            self.assertEqual(self.desfecho('rep.a', 'codex-eventos', conversa, self.manager)[0], 'acesso')
            leitura.assert_not_called()
            self.assertEqual(self.desfecho('rep.a', 'codex-eventos', conversa, None)[3], 'conversa_indisponivel')

    def test_a_que_nao_esta_na_memoria_vem_do_disco_e_a_que_nao_se_le_e_recusada_igual(self):
        ociosa = self.conversas['equipe_a']
        del self.manager.contexts[ociosa]  # saiu da memória (CONF-03: ociosa, ou além do máximo)
        with mock.patch.object(codex_apuracao, 'ler_conversa', wraps=codex_apuracao.ler_conversa) as leitura:
            pelo_gerenciador = self.desfecho('rep.a', 'codex-eventos', {'conversa': ociosa}, self.manager)
        leitura.assert_called_once()
        self.assertEqual(pelo_gerenciador[0], 'acesso')
        self.assertEqual(pelo_gerenciador, self.desfecho('rep.a', 'codex-eventos', {'conversa': ociosa}, None))
        # Apagada: o apagamento definitivo a tira do lugar e depois da memória. Nada se lê, e os dois caminhos recusam igual.
        apagada = self.conversas['do_leitor_a']
        shutil.rmtree(self.root / 'conversas' / apagada)
        self.manager.contexts.pop(apagada)
        recusas = [self.desfecho('leitor.a', 'codex-eventos', {'conversa': apagada}, c) for c in (self.manager, None)]
        self.assertEqual(recusas[0], recusas[1])
        self.assertEqual((recusas[0][0], recusas[0][1], recusas[0][3]), ('recusa', 400, 'conversa_indisponivel'))

    def test_a_que_saiu_do_disco_sem_o_gerenciador_nao_responde_pela_memoria(self):
        """A cena da sonda da Coruja (R1 no eeee2886): a pasta da conversa sai do disco sem passar pelo gerenciador (como no
        apagamento do exemplo na exclusão da conta) e a conversa continua na memória dele. Antes, quem alcançava a apuração
        recebia o acesso e, no servidor, o evento guardado, onde o disco dava 400. Agora a memória só responde com a pasta no
        lugar (um is_dir, sem abrir o arquivo), e os dois caminhos recusam igual, para todo papel."""
        conversa = self.conversas['equipe_a']
        shutil.rmtree(self.root / 'conversas' / conversa)
        self.assertIn(conversa, self.manager.contexts)  # ninguém avisou o gerenciador
        with mock.patch.object(codex_apuracao, 'ler_conversa', wraps=codex_apuracao.ler_conversa) as leitura:
            da_memoria = {login: self.desfecho(login, 'codex-eventos', {'conversa': conversa}, self.manager) for login in LOGINS}
        leitura.assert_not_called()  # pela memória, o arquivo nunca é aberto: basta a pasta não estar lá
        do_disco = {login: self.desfecho(login, 'codex-eventos', {'conversa': conversa}, None) for login in LOGINS}
        self.assertEqual(da_memoria, do_disco)
        self.assertEqual({(d[0], d[1], d[3]) for d in da_memoria.values()}, {('recusa', 400, 'conversa_indisponivel')})


class ServidorTest(unittest.TestCase):
    """O servidor entrega ao portão o gerenciador dele: a conversa que alguém abriu é lida da memória."""

    setUp = portao_http.Http.setUp
    conta, request, entrar = portao_http.Http.conta, portao_http.Http.request, portao_http.Http.entrar
    post, perguntar = portao_http.Http.post, portao_http.Http.perguntar

    def test_o_portao_le_da_memoria_do_gerenciador_do_servidor(self):
        conversa = self.perguntar(self.ana)  # criada pelo gerenciador do servidor: carregada nele
        original, chamadas = autorizacao._conversa, []

        def portao(root, identificador, conversas=None):
            chamadas.append((conversas, autorizacao._carregada(conversas, identificador) is not None))
            return original(root, identificador, conversas)

        with mock.patch.object(autorizacao, '_conversa', side_effect=portao):
            status, eventos = self.post(self.ana, 'codex-eventos', {'conversa': conversa})
            outro_status, outra = self.post(self.bia, 'codex-eventos', {'conversa': conversa})
        self.assertEqual(status, 200, eventos)
        self.assertEqual((outro_status, outra.get('codigo')), (400, 'conversa_indisponivel'), outra)
        self.assertIs(self.server.conversas, self.manager)
        self.assertEqual(chamadas, [(self.manager, True), (self.manager, True)])


if __name__ == '__main__':
    unittest.main()
