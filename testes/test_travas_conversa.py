"""Travas da conversa, commit (1) do item 13: a camada b (ritmo por conta e teto de complementos), o evento trava_acionada sem
o texto da pergunta (T5), a contagem do dono por redação e mês (travas-contagem) e os totais do operador. Sem modelo e sem rede.
"""
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autorizacao  # noqa: E402
from comum import escrever_json, ler_json  # noqa: E402
import erros  # noqa: E402
import rotas_travas  # noqa: E402
import travas_conversa as travas  # noqa: E402
from agente_fluxo_fixture import aguardar_fim, esperar  # noqa: E402
from codex_apuracao import ACTIVE  # noqa: E402
import test_codex_integracao as base  # noqa: E402
from test_acesso import DuasRedacoes  # noqa: E402

PERGUNTA = 'Pergunta sigilosa sobre a fonte Joana Prado e o contrato 41.'


class Temporaria(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        escrever_json(self.root / 'configuracao.json', {'limites': {}})
        env = patch.dict('os.environ', {'VLADO_REGISTRO': ''})
        env.start()
        self.addCleanup(env.stop)
        self.ritmo = travas.Ritmo()


class PortaTest(Temporaria):
    def test_o_ritmo_barra_a_setima_pergunta_na_janela_e_libera_depois(self):
        for n in range(6):
            self.ritmo.reservar(self.root, 'conta-a', conta='conta-a', organizacao='org-a', agora=100.0 + n)
        with self.assertRaises(ValueError) as recusa:
            self.ritmo.reservar(self.root, 'conta-a', conta='conta-a', organizacao='org-a', agora=110.0)
        self.assertEqual(erros.codigo_de(str(recusa.exception)), ('ritmo_de_perguntas', {'limite': 6, 'minutos': 5}))
        self.ritmo.reservar(self.root, 'conta-b', conta='conta-b', organizacao='org-a', agora=110.0)  # outra conta: a janela é dela
        self.ritmo.reservar(self.root, 'conta-a', conta='conta-a', organizacao='org-a', agora=100.0 + 300)  # a primeira saiu da janela
        eventos = list(travas._eventos(self.root, travas._mes(travas._agora())))
        self.assertEqual([(e['camada'], e['categoria'], e['conta']) for e in eventos], [('b', 'ritmo', 'conta-a')])

    def test_a_recusa_nao_consome_a_janela_e_a_vaga_devolvida_volta(self):
        vagas = [self.ritmo.reservar(self.root, 'conta-a', agora=float(n)) for n in range(6)]
        for _ in range(3):
            with self.assertRaises(ValueError):
                self.ritmo.reservar(self.root, 'conta-a', agora=10.0)
        self.ritmo.devolver('conta-a', vagas[3])  # a pergunta foi recusada depois da reserva
        self.ritmo.reservar(self.root, 'conta-a', agora=11.0)
        with self.assertRaises(ValueError):
            self.ritmo.reservar(self.root, 'conta-a', agora=12.0)
        self.ritmo.reservar(self.root, 'conta-a', agora=300.0)  # só a primeira aceita (em 0) saiu

    def test_reservas_paralelas_nao_passam_do_limite(self):
        """N1 da Coruja: conferir e ocupar a vaga na mesma trava; vinte pedidos ao mesmo tempo, seis passam."""
        import threading
        aceitas, largada = [], threading.Barrier(20)

        def pedir():
            largada.wait()
            try:
                aceitas.append(self.ritmo.reservar(self.root, 'conta-a', agora=1.0))
            except ValueError:
                pass
        linhas = [threading.Thread(target=pedir) for _ in range(20)]
        for linha in linhas:
            linha.start()
        for linha in linhas:
            linha.join()
        self.assertEqual(len(aceitas), 6)

    def test_os_numeros_vem_de_limites_e_o_operador_ajusta(self):
        escrever_json(self.root / 'configuracao.json', {'limites': {'perguntas_por_janela': 2, 'janela_de_perguntas_segundos': 60,
                                                                    'complementos_por_conversa': 3}})
        self.ritmo.reservar(self.root, 'x', agora=0.0)
        self.ritmo.reservar(self.root, 'x', agora=1.0)
        with self.assertRaisesRegex(ValueError, '^Você enviou 2 perguntas em 1 minutos'):
            self.ritmo.reservar(self.root, 'x', agora=2.0)
        travas.conferir_complementos(self.root, {'rodadas': ['R001', 'R002']})
        with self.assertRaises(ValueError) as recusa:
            travas.conferir_complementos(self.root, {'rodadas': ['R001', 'R002', 'R003']}, conta='c', organizacao='o')
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'complementos_demais')

    def test_o_tamanho_barra_acima_de_16000_e_registra(self):
        travas.conferir_tamanho(self.root, 'x' * 16000)
        for invalida in ('', '   ', None):
            with self.assertRaises(ValueError):
                travas.conferir_tamanho(self.root, invalida)
        self.assertFalse((self.root / 'registro').exists(), 'a pergunta vazia é engano, não trava')
        with self.assertRaisesRegex(ValueError, 'até 16000 caracteres'):
            travas.conferir_tamanho(self.root, 'y' * 16001, conta='c', organizacao='o')
        eventos = list(travas._eventos(self.root, travas._mes(travas._agora())))
        self.assertEqual([(e['camada'], e['categoria']) for e in eventos], [('b', 'tamanho')])

    def test_o_padrao_e_6_em_5_minutos_e_40_complementos(self):
        import limites
        valores = limites.ler(self.root)
        self.assertEqual((valores['perguntas_por_janela'], valores['janela_de_perguntas_segundos'], valores['complementos_por_conversa']),
                         (6, 300, 40))
        travas.conferir_complementos(self.root, {'rodadas': [f'R{n:03}' for n in range(1, 40)]})
        with self.assertRaises(ValueError):
            travas.conferir_complementos(self.root, {'rodadas': [f'R{n:03}' for n in range(1, 41)]})


class ContagemTest(Temporaria):
    def evento(self, **campos):
        return travas.registrar(self.root, **{'camada': 'c', 'categoria': 'fora_do_escopo', 'conta': 'conta-a',
                                              'organizacao': 'org-a', 'rodada': None, **campos})

    def test_o_evento_nao_leva_texto_e_a_contagem_e_so_da_redacao_e_do_mes(self):
        agora = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        self.evento(momento=agora)
        self.evento(momento=agora, categoria='manipulacao', camada='c')
        self.evento(momento=agora, conta='conta-b', camada='e', categoria='retida', rodada='R003')
        self.evento(momento=agora, enviada_mesmo_assim=True, rodada='R004')
        self.evento(momento=agora, camada='b', categoria='ritmo')
        self.evento(momento=agora, organizacao='org-b', conta='conta-z')
        self.evento(momento=datetime(2026, 10, 31, 23, tzinfo=timezone.utc))
        bruto = (self.root / 'registro/travas/2026-11.jsonl').read_text(encoding='utf-8')
        self.assertNotIn('Joana', bruto)
        self.assertEqual({tuple(sorted(json.loads(l))) for l in bruto.splitlines()},
                         {('camada', 'categoria', 'conta', 'em', 'enviada_mesmo_assim', 'organizacao', 'rodada', 'tipo', 'trava_id')})
        atual = travas.contagem(self.root, 'org-a', 'atual', momento=agora)
        self.assertEqual(atual['mes'], '2026-11')
        self.assertEqual(atual['pessoas'], [
            {'conta': 'conta-a', 'fora_do_escopo': 1, 'manipulacao': 1, 'uso_da_mesa': 0, 'retidas_ou_recusadas': 0,
             'enviadas_mesmo_assim': 1, 'limite': 1},
            {'conta': 'conta-b', 'fora_do_escopo': 0, 'manipulacao': 0, 'uso_da_mesa': 0, 'retidas_ou_recusadas': 1,
             'enviadas_mesmo_assim': 0, 'limite': 0}])
        self.assertEqual(atual['total']['fora_do_escopo'], 1)
        texto = json.dumps(atual)
        for proibido in ('R003', 'R004', 'rodada', '2026-11-28', 'conta-z', 'trava_id'):
            self.assertNotIn(proibido, texto)
        anterior = travas.contagem(self.root, 'org-a', 'anterior', momento=agora)
        self.assertEqual((anterior['mes'], anterior['total']['fora_do_escopo']), ('2026-10', 1))
        self.assertEqual(travas.contagem(self.root, 'org-a', 'anterior', momento=datetime(2026, 1, 5, tzinfo=timezone.utc))['mes'], '2025-12')
        with self.assertRaises(ValueError):
            travas.contagem(self.root, 'org-a', '2026-09')

    def test_os_totais_do_operador_pela_linha_de_comando_sem_conta(self):
        agora = datetime.now(timezone.utc)
        self.evento(momento=agora)
        self.evento(momento=agora, organizacao='org-b', conta='conta-z')
        saida = io.StringIO()
        with patch('comum.ROOT', self.root), redirect_stdout(saida):
            travas.main(['totais'])
        totais = json.loads(saida.getvalue())
        self.assertEqual((totais['total']['fora_do_escopo'], totais['redacoes']), (2, 2))
        self.assertNotIn('conta-', saida.getvalue())

    def test_uma_linha_cortada_nao_derruba_a_contagem(self):
        agora = datetime.now(timezone.utc)
        self.evento(momento=agora)
        with (self.root / f'registro/travas/{travas._mes(agora)}.jsonl').open('ab') as arquivo:
            arquivo.write(b'{"tipo": "trava_aci')
        self.assertEqual(travas.contagem(self.root, 'org-a')['total']['fora_do_escopo'], 1)

    def test_vlado_registro_escolhe_a_pasta(self):
        outra = self.root / 'volume_registro'
        with patch.dict('os.environ', {'VLADO_REGISTRO': str(outra)}):
            self.evento()
        self.assertTrue(list((outra / 'travas').glob('*.jsonl')))


class TetoDaPortaTest(Temporaria):
    def test_as_recusas_da_porta_param_no_teto_do_mes_e_as_outras_camadas_seguem(self):
        """N2 da Coruja: a recusa sem custo não enche o volume; passado o teto, uma marca de cheio e mais nada."""
        with patch.object(travas, '_teto_da_porta', lambda: 2000):
            gravados = [travas.registrar(self.root, camada='b', categoria='ritmo', conta='c', organizacao='o') for _ in range(40)]
            self.assertIsNone(gravados[-1])
            self.assertLess(sum(1 for g in gravados if g), 40)
            mes = travas._mes(travas._agora())
            arquivo = self.root / f'registro/travas/{mes}.jsonl'
            self.assertLessEqual(arquivo.stat().st_size, 2000)
            self.assertTrue(arquivo.with_suffix('.cheio').is_file())
            self.assertIsNotNone(travas.registrar(self.root, camada='c', categoria='manipulacao', conta='c', organizacao='o'))
        self.assertEqual(travas.contagem(self.root, 'o')['total']['manipulacao'], 1)


class RotaTest(DuasRedacoes):
    def setUp(self):
        super().setUp()
        env = patch.dict('os.environ', {'VLADO_REGISTRO': str(self.root / 'registro')})
        env.start()
        self.addCleanup(env.stop)

    def test_so_o_dono_le_e_so_a_propria_redacao(self):
        dono_a = self.principal('dona.a')
        travas.registrar(self.root, camada='c', categoria='fora_do_escopo', conta=self.rep_a, organizacao=dono_a['organizacao']['id'])
        dono_b = self.principal('dono.b')
        travas.registrar(self.root, camada='c', categoria='manipulacao', conta='conta-de-b', organizacao=dono_b['organizacao']['id'])
        autorizacao.conferir(self.root, 'local-contas', dono_a, 'travas-contagem', {'mes': 'atual'})
        visto = rotas_travas.executar(self.root, dono_a, 'travas-contagem', {'mes': 'atual'})
        self.assertEqual([p['conta'] for p in visto['pessoas']], [self.rep_a])
        self.assertEqual(rotas_travas.executar(self.root, dono_b, 'travas-contagem', {})['pessoas'][0]['manipulacao'], 1)
        for login in ('rep.a',):
            with self.assertRaises(autorizacao.Recusa):
                autorizacao.conferir(self.root, 'local-contas', self.principal(login), 'travas-contagem', {'mes': 'atual'})
        with self.assertRaisesRegex(ValueError, 'Campos inválidos'):
            rotas_travas.executar(self.root, dono_a, 'travas-contagem', {'mes': 'atual', 'organizacao': 'outra'})

    def test_o_dono_da_primeira_redacao_ve_a_contagem_das_contas_dele(self):
        """B2 da Coruja: o evento grava a redação do gasto, nunca a chave do livro ('instalacao' na primeira redação)."""
        import acesso
        import custo
        from codex_apuracao import Conversas
        dono_a = self.principal('dona.a')
        self.assertEqual(dono_a['organizacao']['id'], acesso.organizacao_inicial(self.root), 'a dona.a é da primeira redação')
        self.assertEqual(custo.chaves_orcamento(self.rep_a, self.root)['organizacao'], 'instalacao', 'a chave do livro')
        manager = Conversas(self.root)
        with self.assertRaises(ValueError):
            manager.perguntar({'caso': 'caso_a', 'pergunta': 'x' * 16001}, conta=self.rep_a)
        visto = rotas_travas.executar(self.root, dono_a, 'travas-contagem', {'mes': 'atual'})
        self.assertEqual([(p['conta'], p['limite']) for p in visto['pessoas']], [(self.rep_a, 1)])


class PortaNaConversaTest(unittest.TestCase):
    """A porta no caminho de verdade (codex_apuracao.perguntar), com o provedor simulado."""
    setUp = base.CodexIntegrationTest.setUp

    def limites(self, **valores):
        config = ler_json(self.root / 'configuracao.json')
        config['limites'] = valores
        escrever_json(self.root / 'configuracao.json', config)

    def perguntar(self, **extra):
        identificador = self.manager.perguntar({'caso': 'alpha', 'pergunta': PERGUNTA, **extra})['conversa']
        meta = lambda: self.manager.contexts[identificador]['meta']
        esperar(lambda: meta().get('turn_id') or meta()['estado'] not in ACTIVE)
        return identificador

    def preparar(self, **valores):
        self.registro = self.root / 'registro_teste'
        env = patch.dict('os.environ', {'VLADO_REGISTRO': str(self.registro)})
        env.start()
        self.addCleanup(env.stop)
        self.limites(**valores)
        identificador = self.perguntar()
        self.manager.cancelar(identificador)
        aguardar_fim(self.manager, identificador)
        return identificador

    def eventos_sem_a_pergunta(self):
        bruto = ''.join(p.read_text(encoding='utf-8') for p in (self.registro / 'travas').glob('*.jsonl'))
        self.assertNotIn('Joana', bruto)
        self.assertNotIn('contrato 41', bruto)
        return [json.loads(l) for l in bruto.splitlines()]

    def test_a_pergunta_longa_demais_barra_antes_de_abrir_conversa(self):
        self.registro = self.root / 'registro_teste'
        env = patch.dict('os.environ', {'VLADO_REGISTRO': str(self.registro)})
        env.start()
        self.addCleanup(env.stop)
        with self.assertRaisesRegex(ValueError, 'até 16000 caracteres'):
            self.manager.perguntar({'caso': 'alpha', 'pergunta': PERGUNTA + 'x' * 16000})
        self.assertEqual(self.manager.contexts, {}, 'nenhuma conversa')
        self.assertFalse((self.root / 'execucoes/alpha').exists(), 'nada congelou')
        self.assertEqual([(e['camada'], e['categoria']) for e in self.eventos_sem_a_pergunta()], [('b', 'tamanho')])

    def test_a_retomada_passa_pelo_ritmo(self):
        """R1 da Coruja: codex-retomar gasta como uma pergunta e passa pela mesma porta; a recusada devolve a vaga."""
        identificador = self.preparar(perguntas_por_janela=1)
        with self.assertRaises(ValueError) as recusa:
            self.manager.retomar(identificador)
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'ritmo_de_perguntas')
        self.assertEqual([(e['camada'], e['categoria']) for e in self.eventos_sem_a_pergunta()], [('b', 'ritmo')])
        self.manager.ritmo = travas.Ritmo()
        with self.assertRaises((ValueError, KeyError, OSError)):
            self.manager.retomar('f' * 32)  # recusada por outro motivo depois da reserva
        self.assertEqual(len(self.manager.ritmo._pedidos.get('local', [])), 0, 'a vaga voltou')

    def test_o_teto_de_complementos_barra_antes_de_congelar(self):
        identificador = self.preparar(complementos_por_conversa=1)
        with self.assertRaises(ValueError) as recusa:
            self.manager.perguntar({'caso': 'alpha', 'pergunta': PERGUNTA, 'conversa': identificador})
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'complementos_demais')
        self.assertEqual(self.manager.contexts[identificador]['meta']['rodadas'], ['R001'], 'nada congelou')
        self.assertEqual([(e['camada'], e['categoria'], e['rodada']) for e in self.eventos_sem_a_pergunta()], [('b', 'complementos', 'R001')])

    def test_o_ritmo_barra_antes_de_abrir_conversa(self):
        self.preparar(perguntas_por_janela=1)
        conversas = set(self.manager.contexts)
        rodadas = sorted(p.name for p in (self.root / 'execucoes/alpha').iterdir())
        with self.assertRaises(ValueError) as recusa:
            self.manager.perguntar({'caso': 'alpha', 'pergunta': PERGUNTA})
        self.assertEqual(erros.codigo_de(str(recusa.exception))[0], 'ritmo_de_perguntas')
        self.assertEqual(set(self.manager.contexts), conversas, 'nenhuma conversa nova')
        self.assertEqual(sorted(p.name for p in (self.root / 'execucoes/alpha').iterdir()), rodadas, 'nada congelou')
        self.assertEqual([(e['camada'], e['categoria']) for e in self.eventos_sem_a_pergunta()], [('b', 'ritmo')])

if __name__ == '__main__':
    unittest.main()
