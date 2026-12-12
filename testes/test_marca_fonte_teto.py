"""As marcas ``[fonte:...]`` do briefing e das mensagens: um teto de 200 caracteres e nenhum ``[fonte:`` solto (12/12).

Primeiro achado da Coruja: uma linha só com ``[fonte:`` repetido, sem fechar, custava o quadrado do comprimento numa
busca só, e a Mesa inteira parava (10,9 s com 100 mil caracteres, 171,6 s com 400 mil). Daí o teto de 200 caracteres
no miolo, o mesmo da tela (interface/leitura.js).

Depois veio o B1 dela sobre c0cab8ed: com o teto, uma marca de 275 caracteres deixou de ser marca e passava como texto,
sem leitura por trás. A síntese era publicada sem aviso, e a fidelidade contava 0 inválidas. Agora todo ``[fonte:`` que
não abre uma marca válida é uma marca inválida (comum.marcas_de_fonte), em cada lugar que lê as marcas:
- a síntese a recusa com frase própria;
- a camada e a trata como fonte que a conversa não conhece;
- o aviso do fim da conversa e a fidelidade a contam como inválida;
- a conferência do briefing a recusa.
A conta continua linear: cada ``[fonte:`` é achado e casado naquela posição, sem procurar o ``]`` até o fim da linha.
Os prazos são de CPU da própria thread (time.thread_time), que a máquina carregada não estica. A expressão antiga
gastava segundos de CPU com a linha hostil.
"""
import json
import random
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import codex_apuracao  # noqa: E402
import comum  # noqa: E402
import conferencia_briefing  # noqa: E402
import fidelidade  # noqa: E402
import travas_conversa  # noqa: E402

ANTIGA = re.compile(r'\[fonte:([^\]\n]+)\]')
HOSTIL = '[fonte:' * 57_143  # cerca de 400 mil caracteres, nenhuma marca fechada
REFERENCIA = 'a1b2c3d4' * 8  # um sha256: 64 caracteres hex
LONGA = 'Relatório sintético inventado, página 3, trecho: «' + 'valor pago acima do contratado, ' * 7 + '»'
assert len(LONGA) == 275, len(LONGA)  # a da sonda da Coruja: uma descrição de fonte com trecho, sem leitura por trás
COM_A_LONGA = f'O relatório confirma o valor. [fonte:{LONGA}]'
SEM_FECHAR = 'O relatório confirma o valor. [fonte:' + REFERENCIA + ' e o texto segue sem fechar a marca.'
COM_A_REAL = f'O relatório confirma o valor. [fonte:{REFERENCIA}]'


class Cronometro:
    """O tempo de CPU desta thread no bloco: a conta das marcas é feita aqui, e a carga de outros processos não o estica."""

    def __enter__(self):
        self.inicio = time.thread_time()
        return self

    def __exit__(self, *_):
        self.segundos = time.thread_time() - self.inicio


class MarcasDeFonteTest(unittest.TestCase):
    """comum.marcas_de_fonte, que todos os lugares usam."""

    def test_a_real_e_valida_e_as_outras_formas_sao_invalidas_pelo_comeco(self):
        self.assertEqual(comum.marcas_de_fonte(COM_A_REAL), ([REFERENCIA], []))
        for texto in (COM_A_LONGA, SEM_FECHAR, 'Vazia: [fonte:].', 'Só espaço: [fonte:  ].', 'Cortada: [fonte:abc\ndef].',
                      f'No fim: [fonte:{REFERENCIA}'):
            with self.subTest(texto=texto[:30]):
                validas, invalidas = comum.marcas_de_fonte(texto)
                self.assertEqual(validas, [])
                self.assertEqual(len(invalidas), 1)
                self.assertTrue(invalidas[0].startswith('[fonte:'))
                self.assertLessEqual(len(invalidas[0]), 40)
                self.assertNotIn('\n', invalidas[0])
        self.assertEqual(comum.marcas_de_fonte('[fonte:] e [fonte:REFERENCIA].')[1], ['[fonte:]'])  # não invade a seguinte

    def test_o_limite_e_o_da_tela(self):
        self.assertEqual(comum.marcas_de_fonte(f'[fonte:{"x" * 200}]'), (['x' * 200], []))
        self.assertEqual(len(comum.marcas_de_fonte(f'[fonte:{"x" * 201}]')[1]), 1)

    def test_no_texto_que_ainda_chega_a_marca_aberta_no_fim_espera(self):
        self.assertEqual(comum.marcas_de_fonte(f'Veja [fonte:{REFERENCIA[:20]}', parcial=True), ([], []))
        self.assertEqual(len(comum.marcas_de_fonte(f'Veja [fonte:{"x" * 201}', parcial=True)[1]), 1)  # passou do teto
        self.assertEqual(len(comum.marcas_de_fonte('Veja [fonte:abc\nE segue.', parcial=True)[1]), 1)  # cortada

    def test_a_linha_hostil_e_linear(self):
        with Cronometro() as tempo:
            validas, invalidas = comum.marcas_de_fonte(HOSTIL + f'\nE a fonte: [fonte:{REFERENCIA}].\n')
        self.assertLess(tempo.segundos, 1)
        self.assertEqual((validas, len(invalidas)), ([REFERENCIA], 57_143))
        with Cronometro() as antiga:
            ANTIGA.findall('[fonte:' * 2_000)  # a de antes, em 14 mil caracteres, para ver que o cronômetro mede
        self.assertGreater(antiga.segundos, 0.02)

    def test_as_validas_sao_as_da_expressao_antiga_em_linhas_sorteadas(self):
        """Até 200 caracteres, a marca válida é a que a expressão antiga achava (menos a de miolo em branco); cada outro
        ``[fonte:`` é uma inválida."""
        pedacos = ['[fonte:', ']', '\n', ' ', 'a', REFERENCIA, 'texto ', '[', '[fonte:]', '[fonte:x]', 'é', '\t', ':']
        sorteio = random.Random(20261212)
        achadas = 0
        for _ in range(20_000):
            linha = ''.join(sorteio.choice(pedacos) for _ in range(sorteio.randint(1, 12)))
            if len(linha) > 208:  # nenhum miolo passa de 200 (acima disso, test_o_limite_e_o_da_tela)
                continue
            validas, invalidas = comum.marcas_de_fonte(linha)
            esperadas = [m for m in ANTIGA.findall(linha) if m.strip()]
            self.assertEqual(validas, esperadas, repr(linha))
            achadas += len(validas)
            self.assertEqual(sum(m.count('[fonte:') for m in validas) + len(validas) + len(invalidas),
                             linha.count('[fonte:'), repr(linha))
        self.assertGreater(achadas, 5_000)

    def test_as_expressoes_que_ficaram_tem_o_teto(self):
        """As que ainda leem a marca válida para tirá-la do texto, com o mesmo teto: lineares na linha hostil."""
        for expressao in (comum._MARCA_DE_FONTE, conferencia_briefing._RE_FONTE, travas_conversa.PADRAO_FONTE,
                          fidelidade._RE_FONTE):
            with self.subTest(expressao=expressao.pattern), Cronometro() as tempo:
                self.assertEqual(expressao.sub(' ', HOSTIL), HOSTIL)
                self.assertEqual(expressao.findall(f'[fonte:{"x" * 201}]'), [])
            self.assertLess(tempo.segundos, 1)


class CamadaETest(unittest.TestCase):
    """travas_conversa: a saída que cita fonte que a conversa não conhece não vai à tela (camada e)."""

    def setUp(self):
        self.conferencia = travas_conversa.ConferenciaDaSaida()

    def test_a_marca_longa_e_a_sem_fechar_sao_fonte_que_a_conversa_nao_conhece(self):
        for texto in (COM_A_LONGA, SEM_FECHAR):
            with self.subTest(texto=texto[:50]):
                self.assertEqual(self.conferencia.motivo(texto, referencias={REFERENCIA}), 'fonte_inexistente')
                desconhecidas = travas_conversa.fontes_desconhecidas(texto, {REFERENCIA})
                self.assertEqual(len(desconhecidas), 1)
                self.assertTrue(desconhecidas[0].startswith('[fonte:'))

    def test_a_real_conhecida_passa(self):
        self.assertIsNone(self.conferencia.motivo(COM_A_REAL, referencias={REFERENCIA}))
        self.assertEqual(travas_conversa.fontes_desconhecidas(COM_A_REAL, {REFERENCIA}), [])
        self.assertIsNone(self.conferencia.motivo(SEM_FECHAR, referencias=None))  # sem referências, não confere fontes

    def test_na_saida_em_fluxo_a_marca_aberta_no_fim_espera_o_resto(self):
        self.assertIsNone(self.conferencia.motivo(f'Veja [fonte:{REFERENCIA[:20]}', referencias={REFERENCIA}, parcial=True))
        self.assertEqual(self.conferencia.motivo(f'Veja [fonte:{LONGA}', referencias={REFERENCIA}, parcial=True),
                         'fonte_inexistente')

    def test_a_linha_hostil(self):
        with Cronometro() as tempo:
            self.assertEqual(self.conferencia.motivo(HOSTIL, referencias={REFERENCIA}), 'fonte_inexistente')
            # Cada uma pelo começo, de até 40 caracteres: iguais, menos as do fim da linha.
            self.assertLessEqual(len(travas_conversa.fontes_desconhecidas(HOSTIL, {REFERENCIA})), 6)
        self.assertLess(tempo.segundos, 1)


class AvisoDoFimDaConversaTest(unittest.TestCase):
    """codex_apuracao.referencias_sem_leitura: o aviso «referência(s) da resposta sem leitura registrada»."""

    def test_a_marca_longa_e_a_sem_fechar_contam_e_a_real_lida_nao(self):
        self.assertEqual(codex_apuracao.referencias_sem_leitura([COM_A_REAL], {REFERENCIA: {}}), [])
        for texto in (COM_A_LONGA, SEM_FECHAR):
            with self.subTest(texto=texto[:50]):
                sem_leitura = codex_apuracao.referencias_sem_leitura([COM_A_REAL, texto], {REFERENCIA: {}})
                self.assertEqual(len(sem_leitura), 1)
                self.assertTrue(sem_leitura[0].startswith('[fonte:'))

    def test_a_linha_hostil(self):
        with Cronometro() as tempo:
            self.assertLessEqual(len(codex_apuracao.referencias_sem_leitura([HOSTIL], {})), 6)  # pelo começo, como acima
        self.assertLess(tempo.segundos, 1)


class FidelidadeTest(unittest.TestCase):
    """fidelidade.medir_fontes_do_briefing: cada marca é uma fonte, e a fora da forma é inválida."""

    FERRAMENTAS = {'registros': 1, 'lidas': {REFERENCIA: {'acao': 'ler', 'documento_id': 'D001'}}, 'devolvidas': {}}

    def medir(self, texto):
        return fidelidade.medir_fontes_do_briefing(texto, self.FERRAMENTAS, lambda _: True)

    def test_a_marca_longa_e_a_sem_fechar_sao_invalidas(self):
        for texto in (COM_A_LONGA, SEM_FECHAR):
            with self.subTest(texto=texto[:50]):
                medida = self.medir(f'{COM_A_REAL}\n{texto}')
                self.assertEqual((medida['total'], medida['invalidas']), (2, 1))
                self.assertEqual([i['motivo'] for i in medida['itens']], ['marca_fora_da_forma'])
                self.assertTrue(medida['itens'][0]['referencia'].startswith('[fonte:'))

    def test_a_real_lida_e_valida(self):
        medida = self.medir(COM_A_REAL)
        self.assertEqual((medida['total'], medida['invalidas'], medida['itens']), (1, 0, []))

    def test_a_linha_hostil(self):
        with Cronometro() as tempo:
            medida = self.medir(HOSTIL)
        self.assertLess(tempo.segundos, 1)
        self.assertEqual((medida['total'], medida['invalidas']), (57_143, 57_143))
        self.assertLessEqual(len(medida['itens']), 6)  # cada uma pelo começo, como na camada e


class ConferenciaDoBriefingTest(unittest.TestCase):
    """conferencia_briefing.conferir: a recusa ``fonte_fora_da_forma``."""

    DADOS = {'achados': [{'id': 'A001', 'versoes': [{'versao': 1, 'redacao': 'O relatório confirma o valor.',
                                                      'natureza': 'declaracao_documental'}]}],
             'vinculos': [{'achado_id': 'A001', 'versao': 1, 'evidencia_id': 'E001', 'papel': 'suporte'}],
             'evidencias': [{'id': 'E001', 'trecho': 'O relatório confirma o valor.', 'localizador': {}}]}

    def tipos(self, texto):
        return [r['tipo'] for r in conferencia_briefing.conferir(f'[A001@v1] {texto}', self.DADOS, {'E001': REFERENCIA})
                ['recusas'] if r['tipo'].startswith('fonte_')]

    def test_a_marca_longa_e_a_sem_fechar_sao_recusadas(self):
        for texto in (COM_A_LONGA, SEM_FECHAR):
            with self.subTest(texto=texto[:50]):
                self.assertEqual(self.tipos(texto), ['fonte_fora_da_forma'])

    def test_a_real_de_achado_passa(self):
        self.assertEqual(self.tipos(COM_A_REAL), [])

    def test_a_linha_hostil(self):
        with Cronometro() as tempo:
            self.assertEqual(self.tipos(HOSTIL[:100_002]), ['fonte_fora_da_forma'])
        self.assertLess(tempo.segundos, 1)


class SinteseNaRodadaSinteticaTest(unittest.TestCase):
    """De ponta a ponta, na rodada sintética de test_fidelidade (provedor simulado, sem rede e sem modelo), como a sonda
    da Coruja: o guardar da síntese recusa a marca longa, a sem fechar e a linha hostil; a real é aceita, e a conversa
    termina concluída, sem a frase da marca inválida e com a fidelidade contando 1 fonte e 0 inválidas."""

    def test_a_sintese(self):
        import test_fidelidade as base
        from codex_apuracao import Conversas
        ferramenta_da_casa, recusas, tempos = Conversas.ferramenta, [], []
        tentativas = [COM_A_LONGA, SEM_FECHAR, 'O relatório confirma o valor.\n' + HOSTIL[:100_002]]

        def ferramenta(gerenciador, identificador, args):
            sintese = args.get('acao') == 'guardar' and args.get('etapa') == 'sintese'
            while sintese and tentativas:
                dados = json.loads(args['texto'])
                dados['texto'] += '\n' + tentativas.pop(0)
                with Cronometro() as tempo:
                    with self.assertRaises(ValueError) as recusa:
                        ferramenta_da_casa(gerenciador, identificador, {**args, 'texto': json.dumps(dados, ensure_ascii=False)})
                recusas.append(str(recusa.exception))
                tempos.append(tempo.segundos)
            return ferramenta_da_casa(gerenciador, identificador, args)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta, \
                mock.patch.object(Conversas, 'ferramenta', ferramenta), \
                mock.patch.object(travas_conversa, 'TETO_DE_FONTE_DESCONHECIDA', 10):  # três recusas antes da aceita
            rodada = base._rodada_sintetica(Path(pasta))
            run = Path(pasta) / 'execucoes' / base.CASO / rodada['rodada']
            # Fora de saidas/, onde cada entrega fica como veio, também a recusada (a geração bruta nunca é reescrita).
            publicados = [p for p in run.rglob('*') if p.is_file() and 'saidas' not in p.relative_to(run).parts
                          and 'confirma o valor' in p.read_text(encoding='utf-8', errors='replace')]
            fontes = fidelidade.medir(Path(pasta), base.CASO, rodada['rodada'], 'r3_sintese')['citacoes']['fontes_no_briefing']
        self.assertEqual(len(recusas), 3)
        for recusa in recusas:
            self.assertIn('Síntese contém marca [fonte:...] fora da forma', recusa)
            self.assertNotIn('valor pago', recusa)  # nada do que o modelo escreveu volta na recusa
        self.assertLess(max(tempos[2:]), 1, tempos)  # a linha hostil, com 100 mil caracteres (antes, 10,9 s)
        self.assertEqual(rodada['estado'], 'concluido')
        self.assertEqual(publicados, [])
        self.assertEqual([d for tipo, d in rodada['eventos'] if tipo == 'aviso'], [])
        self.assertEqual((fontes['total'], fontes['invalidas']), (1, 0))


if __name__ == '__main__':
    unittest.main()
