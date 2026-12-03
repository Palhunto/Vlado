"""Vários sites por apuração (item 12, P63): a lista de até 10 domínios exatos do modo «documentos + web», que só o dono muda.

Cobre o formato do manifesto (``sites``, ``versao_dos_sites``, ``historico``; o manifesto antigo, com um domínio, lido como lista de um), a mudança da lista
(versão nova do manifesto, quem, quando, o hash; a lista nunca fica vazia; a versão velha é recusada; remover não apaga capturas), a captura (o site sai do endereço;
cada captura guarda o domínio e a versão da lista), a rede por site (cada proteção vale para cada site, o 2º e o 10º como o 1º) e o isolamento entre apurações.
Sem internet e sem modelo: a rede é o servidor local de ``test_fontes_web`` e baixadores falsos.
"""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import autorizacao
import fontes_web
import rotas_documentos
from comum import escrever_json, ler_json
from indice_sqlite import pesquisar
from nova_rodada import criar_rodada
from test_fontes_web import PAGINA, _Base

DONO = {'id': 'conta-dona', 'nome': 'Dona Ana'}
SITES = ['site-a.exemplo.gov.br', {'dominio': 'Site-B.Exemplo.Gov.Br.', 'apelido': 'Prefeitura'}, 'site-c.exemplo.gov.br']


def baixador(conteudo=PAGINA):
    """Um baixador falso (sem rede): devolve a página como se o site a tivesse entregue, e guarda o que recebeu."""
    chamadas = []

    def baixar(url, dominio):
        chamadas.append((url, dominio))
        return {'url_final': url, 'status_http': 200, 'cabecalhos': {'content-type': 'text/html'}, 'redirecionamentos': [], 'conteudo': conteudo,
                'tipo_conteudo': 'text/html', 'charset': 'utf-8', 'endereco_ip': '93.184.216.34'}
    baixar.chamadas = chamadas
    return baixar


class _BaseSites(_Base):
    def criar_sites(self, sites=SITES, caso='web'):
        return self.criar(caso, modo_fontes='documentos_web', dominio_permitido=sites)

    def bloco(self, caso='web'):
        return self.manifesto(caso)['fontes_web']

    def mudar(self, acao, dominio, *, caso='web', versao=None, **extra):
        versao = versao if versao is not None else fontes_web.modo_do_caso(self.manifesto(caso))['versao_dos_sites']
        return fontes_web.mudar_sites(self.root, caso, acao, dominio, anterior_versao=versao, conta=DONO, **extra)


class CriacaoDaListaTest(_BaseSites):
    def test_a_lista_normaliza_guarda_o_apelido_e_comeca_na_versao_1(self):
        self.criar_sites()
        bloco = self.bloco()
        self.assertEqual(bloco['sites'], [{'dominio': 'site-a.exemplo.gov.br'}, {'dominio': 'site-b.exemplo.gov.br', 'apelido': 'Prefeitura'}, {'dominio': 'site-c.exemplo.gov.br'}])
        self.assertEqual(bloco['versao_dos_sites'], 1)
        self.assertNotIn('dominio_permitido', bloco, 'o manifesto novo não guarda o campo do domínio único')
        (criada,) = bloco['historico']
        self.assertEqual((criada['versao'], criada['acao'], criada['por'], criada['dominios']), (1, 'criada', 'criacao_do_caso', ['site-a.exemplo.gov.br', 'site-b.exemplo.gov.br', 'site-c.exemplo.gov.br']))
        self.assertRegex(criada['lista_sha256'], r'^[0-9a-f]{64}$')

    def test_uma_string_so_vira_lista_de_um_e_quem_le_o_campo_antigo_ve_o_primeiro_site(self):
        recibo = self.criar(modo_fontes='documentos_web', dominio_permitido='Exemplo.Gov.Br')
        self.assertEqual(self.bloco()['sites'], [{'dominio': 'exemplo.gov.br'}])
        inventario = recibo['inventario']['fontes_web']
        self.assertEqual((inventario['dominio_permitido'], [s['dominio'] for s in inventario['sites']], inventario['versao_dos_sites']), ('exemplo.gov.br', ['exemplo.gov.br'], 1))

    def test_o_documental_continua_sem_lista(self):
        self.criar()
        self.assertEqual(self.bloco(), {'modo': 'somente_documental', 'dominio_permitido': None})

    def test_as_recusas_da_lista_na_criacao(self):
        casos = {
            'vazia': ([], 'Informe o domínio permitido'),
            'onze sites': ([f'site{i}.exemplo.gov.br' for i in range(11)], 'até 10 sites'),
            'repetido': (['a.exemplo.gov.br', 'A.EXEMPLO.gov.br.'], 'já está na lista'),
            'com caminho': (['https://a.exemplo.gov.br/pagina'], 'Domínio permitido'),
            'com porta': (['a.exemplo.gov.br:8443'], 'Domínio permitido'),
            'curinga': (['*.exemplo.gov.br'], 'Domínio permitido'),
            'ip privado': (['10.0.0.5'], 'interno'),
            'loopback': (['127.0.0.2'], 'interno'),
            'metadados': (['169.254.169.254'], 'interno'),
            'localhost': (['localhost'], 'interno'),
            'subdominio local': (['impressora.local'], 'interno'),
            'nome sem ponto': (['intranet'], 'interno'),
            'loopback escrito curto (inet_aton)': (['127.1'], 'interno'),
            'loopback em hexadecimal': (['0x7f.0.0.1'], 'interno'),
            'endereço em um número só': (['2130706433'], 'interno'),
            'curinga de DNS com IP privado': (['10.0.0.1.nip.io'], 'interno'),
            'curinga de DNS com loopback': (['127.0.0.1.sslip.io'], 'interno'),
            'curinga de DNS para localhost': (['app.localtest.me'], 'interno'),
            'ß vira ss no IDNA 2003': (['straße.exemplo.gov.br'], 'Domínio permitido inválido'),
            'ς vira σ no IDNA 2003': (['ς.exemplo.gov.br'], 'Domínio permitido inválido'),
            'letra de largura inteira': (['ａ.exemplo.gov.br'], 'Domínio permitido inválido'),
            'apelido grande': ([{'dominio': 'a.exemplo.gov.br', 'apelido': 'x' * 61}], 'Apelido do site'),
            'campo extra': ([{'dominio': 'a.exemplo.gov.br', 'caminho': '/x'}], 'só o domínio'),
        }
        for nome, (sites, trecho) in casos.items():
            with self.subTest(nome):
                with self.assertRaisesRegex(ValueError, trecho):
                    fontes_web.definir_modo('documentos_web', sites)

    def test_nome_com_acento_vira_punycode_e_o_resto_do_unicode_que_o_idna_2003_muda_e_recusado(self):
        self.assertEqual(fontes_web.normalizar_site('Mañana.Exemplo.gov.br'), {'dominio': 'xn--maana-pta.exemplo.gov.br'})
        self.assertEqual(fontes_web.normalizar_site('São-Paulo.sp.gov.br'), {'dominio': 'xn--so-paulo-rza.sp.gov.br'})
        self.assertEqual(fontes_web.normalizar_site('xn--maana-pta.exemplo.gov.br'), {'dominio': 'xn--maana-pta.exemplo.gov.br'})

    def test_dez_sites_cabem(self):
        sites = [f'site{i}.exemplo.gov.br' for i in range(10)]
        self.criar_sites(sites)
        self.assertEqual([s['dominio'] for s in self.bloco()['sites']], sites)

    def test_o_pedido_com_sites_e_com_dominio_juntos_e_recusado(self):
        self.assertEqual(rotas_documentos._sites_do_pedido({'sites': SITES}), SITES)
        self.assertEqual(rotas_documentos._sites_do_pedido({'dominio_permitido': 'a.exemplo.gov.br'}), 'a.exemplo.gov.br')
        with self.assertRaisesRegex(ValueError, 'não os dois'):
            rotas_documentos._sites_do_pedido({'sites': SITES, 'dominio_permitido': 'a.exemplo.gov.br'})

    def test_o_manifesto_antigo_e_lido_como_lista_de_um_e_a_primeira_mudanca_o_atualiza(self):
        self.criar_sites(['antigo.exemplo.gov.br'])
        caminho = self.root / 'casos/web/manifesto.json'
        manifesto = ler_json(caminho)
        manifesto['fontes_web'] = {'modo': 'documentos_web', 'dominio_permitido': 'antigo.exemplo.gov.br', 'definido_em_utc': '2026-11-01T10:00:00+00:00', 'definido_por': 'criacao_do_caso'}
        escrever_json(caminho, manifesto)
        lido = fontes_web.modo_do_caso(ler_json(caminho))
        self.assertEqual(([s['dominio'] for s in lido['sites']], lido['versao_dos_sites'], lido['dominio_permitido']), (['antigo.exemplo.gov.br'], 1, 'antigo.exemplo.gov.br'))
        self.assertEqual(fontes_web.listar(self.root, 'web')['sites'], [{'dominio': 'antigo.exemplo.gov.br', 'apelido': None, 'capturas': 0}])
        self.mudar('adicionar', 'novo.exemplo.gov.br')
        bloco = self.bloco()
        self.assertEqual(([s['dominio'] for s in bloco['sites']], bloco['versao_dos_sites']), (['antigo.exemplo.gov.br', 'novo.exemplo.gov.br'], 2))
        self.assertNotIn('dominio_permitido', bloco)
        self.assertEqual([h['acao'] for h in bloco['historico']], ['criada', 'incluido'])
        self.assertEqual(bloco['definido_por'], 'criacao_do_caso', 'o que o manifesto já guardava se mantém')

    def test_manifesto_adulterado_e_recusado(self):
        self.criar_sites()
        caminho = self.root / 'casos/web/manifesto.json'
        original = ler_json(caminho)
        for nome, mudar in {
            'lista vazia': lambda b: b.update(sites=[]),
            'onze': lambda b: b.update(sites=[{'dominio': f's{i}.exemplo.gov.br'} for i in range(11)]),
            'repetidos': lambda b: b.update(sites=[{'dominio': 'a.exemplo.gov.br'}, {'dominio': 'a.exemplo.gov.br'}]),
            'sem normalizar': lambda b: b.update(sites=[{'dominio': 'A.Exemplo.gov.br'}]),
            'versao nula': lambda b: b.update(versao_dos_sites=0),
            'historico que não confere': lambda b: b.update(versao_dos_sites=7),
            'campo antigo junto': lambda b: b.update(dominio_permitido='a.exemplo.gov.br'),
        }.items():
            with self.subTest(nome):
                manifesto = deepcopy(original)
                mudar(manifesto['fontes_web'])
                with self.assertRaises(ValueError):
                    fontes_web.modo_do_caso(manifesto)


class MudarSitesTest(_BaseSites):
    def test_adicionar_grava_versao_nova_do_manifesto_com_quem_quando_qual_e_o_hash(self):
        self.criar_sites()
        antes = ler_json(self.root / 'casos/web/manifesto.json')
        resposta = self.mudar('adicionar', ' Site-D.Exemplo.gov.br ', apelido='  Câmara ')
        depois = ler_json(self.root / 'casos/web/manifesto.json')
        self.assertEqual(depois['fontes_web']['versao_dos_sites'], 2)
        self.assertEqual(depois['fontes_web']['sites'][-1], {'dominio': 'site-d.exemplo.gov.br', 'apelido': 'Câmara'})
        entrada = depois['fontes_web']['historico'][-1]
        self.assertEqual((entrada['versao'], entrada['acao'], entrada['dominio'], entrada['apelido'], entrada['por']), (2, 'incluido', 'site-d.exemplo.gov.br', 'Câmara', 'Dona Ana'))
        self.assertRegex(entrada['em_utc'], r'^\d{4}-\d{2}-\d{2}T')
        self.assertEqual(entrada['lista_sha256'], fontes_web._lista_sha256(depois['fontes_web']['sites']))
        self.assertNotEqual(entrada['lista_sha256'], depois['fontes_web']['historico'][0]['lista_sha256'])
        self.assertEqual((depois['revisao_cadastro'], depois['corpus_id']), (antes['revisao_cadastro'] + 1, f'web_v{antes["revisao_cadastro"] + 1}'), 'versão nova do manifesto')
        self.assertEqual(depois['protocolo'], {'piloto_estabilizado': False, 'teste_principal_autorizado': False})
        self.assertEqual((resposta['versao_dos_sites'], [s['dominio'] for s in resposta['sites']], resposta['mudanca']['por']), (2, ['site-a.exemplo.gov.br', 'site-b.exemplo.gov.br', 'site-c.exemplo.gov.br', 'site-d.exemplo.gov.br'], 'Dona Ana'))
        self.assertEqual(antes['documentos'], depois['documentos'], 'os documentos não mudam')

    def test_as_recusas_ao_adicionar_e_nada_e_gravado(self):
        self.criar_sites()
        antes = self.manifesto_bytes()
        casos = {
            'repetido': (lambda: self.mudar('adicionar', 'SITE-A.exemplo.gov.br'), 'já está na lista'),
            'interno': (lambda: self.mudar('adicionar', '192.168.0.10'), 'interno'),
            'localhost': (lambda: self.mudar('adicionar', 'localhost'), 'interno'),
            'com caminho': (lambda: self.mudar('adicionar', 'x.exemplo.gov.br/pagina'), 'Domínio permitido'),
            'em branco': (lambda: self.mudar('adicionar', ''), 'Informe o domínio'),
            'apelido grande': (lambda: self.mudar('adicionar', 'x.exemplo.gov.br', apelido='a' * 61), 'Apelido do site'),
            'versão velha': (lambda: self.mudar('adicionar', 'x.exemplo.gov.br', versao=7), 'mudou desde que você abriu'),
            'sem versão': (lambda: fontes_web.mudar_sites(self.root, 'web', 'adicionar', 'x.exemplo.gov.br', conta=DONO), 'versão da lista'),
            'versão booleana': (lambda: self.mudar('adicionar', 'x.exemplo.gov.br', versao=True), 'versão da lista'),
            'ação desconhecida': (lambda: self.mudar('trocar', 'x.exemplo.gov.br'), 'adicionar ou remover'),
        }
        for nome, (chamar, trecho) in casos.items():
            with self.subTest(nome), self.assertRaisesRegex(ValueError, trecho):
                chamar()
        self.assertEqual(self.manifesto_bytes(), antes)

    def test_o_decimo_primeiro_site_e_recusado(self):
        self.criar_sites([f'site{i}.exemplo.gov.br' for i in range(10)])
        antes = self.manifesto_bytes()
        with self.assertRaisesRegex(ValueError, 'limite de uma apuração'):
            self.mudar('adicionar', 'onze.exemplo.gov.br')
        self.assertEqual(self.manifesto_bytes(), antes)

    def test_remover_tira_o_site_registra_quem_removeu_e_a_lista_nunca_fica_vazia(self):
        self.criar_sites(['a.exemplo.gov.br', {'dominio': 'b.exemplo.gov.br', 'apelido': 'TCE'}])
        resposta = self.mudar('remover', 'B.exemplo.gov.br')
        bloco = self.bloco()
        self.assertEqual([s['dominio'] for s in bloco['sites']], ['a.exemplo.gov.br'])
        self.assertEqual((bloco['versao_dos_sites'], bloco['historico'][-1]['acao'], bloco['historico'][-1]['dominio'], bloco['historico'][-1]['apelido']), (2, 'removido', 'b.exemplo.gov.br', 'TCE'))
        self.assertEqual([r['dominio'] for r in resposta['removidos']], ['b.exemplo.gov.br'])
        antes = self.manifesto_bytes()
        with self.assertRaisesRegex(ValueError, 'ao menos um site'):
            self.mudar('remover', 'a.exemplo.gov.br')
        with self.assertRaisesRegex(ValueError, 'não está na lista'):
            self.mudar('remover', 'zzz.exemplo.gov.br')
        self.assertEqual(self.manifesto_bytes(), antes)

    def test_um_site_removido_pode_voltar_e_deixa_de_aparecer_como_removido(self):
        self.criar_sites(['a.exemplo.gov.br', 'b.exemplo.gov.br'])
        self.mudar('remover', 'b.exemplo.gov.br')
        self.assertEqual([r['dominio'] for r in fontes_web.listar(self.root, 'web')['removidos']], ['b.exemplo.gov.br'])
        self.mudar('adicionar', 'b.exemplo.gov.br')
        listado = fontes_web.listar(self.root, 'web')
        self.assertEqual(([s['dominio'] for s in listado['sites']], listado['removidos'], listado['versao_dos_sites']), (['a.exemplo.gov.br', 'b.exemplo.gov.br'], [], 3))
        self.assertEqual([h['acao'] for h in listado['historico']], ['incluido', 'removido', 'criada'], 'o histórico vem da versão mais nova para a mais antiga')

    def test_quem_muda_e_a_conta_ou_o_autor_declarado_no_modo_local(self):
        self.criar_sites(['a.exemplo.gov.br'])
        self.mudar('adicionar', 'b.exemplo.gov.br')
        fontes_web.mudar_sites(self.root, 'web', 'adicionar', 'c.exemplo.gov.br', anterior_versao=2, autor='Ana Lima')
        fontes_web.mudar_sites(self.root, 'web', 'adicionar', 'd.exemplo.gov.br', anterior_versao=3)
        self.assertEqual([h['por'] for h in self.bloco()['historico']], ['criacao_do_caso', 'Dona Ana', 'Ana Lima (autor declarado)', 'operador_local'])
        for ruim in ('x' * 121, 'Ana\nLima', 7):
            with self.subTest(ruim), self.assertRaisesRegex(ValueError, 'Autor da mudança'):
                fontes_web.mudar_sites(self.root, 'web', 'adicionar', 'e.exemplo.gov.br', anterior_versao=4, autor=ruim)

    def test_caso_somente_documental_nao_tem_lista(self):
        self.criar()
        antes = self.manifesto_bytes()
        with self.assertRaisesRegex(ValueError, 'somente documental'):
            self.mudar('adicionar', 'x.exemplo.gov.br', versao=1)
        self.assertEqual(self.manifesto_bytes(), antes)

    def test_a_rota_so_aceita_os_campos_dela_e_leva_a_conta(self):
        self.criar_sites(['a.exemplo.gov.br'])
        with self.assertRaisesRegex(ValueError, 'Campos não permitidos'):
            fontes_web.rota(self.root, fontes_web.SITES, {'caso': 'web', 'acao': 'adicionar', 'dominio': 'b.exemplo.gov.br', 'anterior_versao': 1, 'caminho': '../x'}, conta=DONO)
        resposta = fontes_web.rota(self.root, fontes_web.SITES, {'caso': 'web', 'acao': 'adicionar', 'dominio': 'b.exemplo.gov.br', 'apelido': 'TCE', 'anterior_versao': 1}, conta=DONO)
        self.assertEqual((resposta['mudanca']['por'], resposta['sites'][1]), ('Dona Ana', {'dominio': 'b.exemplo.gov.br', 'apelido': 'TCE', 'capturas': 0}))
        self.assertIn(fontes_web.SITES, fontes_web.OPERACOES)

    def test_so_o_dono_muda_a_lista_e_os_outros_papeis_leem_a_lista(self):
        com = {p: autorizacao.capacidades(None, 'local-contas', {'papel': p}) for p in autorizacao.PAPEIS}
        self.assertEqual({p for p, ops in com.items() if fontes_web.SITES in ops}, {'dono'})
        self.assertEqual({p for p, ops in com.items() if fontes_web.CAPTURAR in ops}, {'dono'}, 'como a captura: cada site novo amplia a superfície de rede')
        self.assertTrue(all(fontes_web.LISTAR in com[p] for p in ('dono', 'editor', 'reporter', 'leitor')))


class CapturaPorSiteTest(_BaseSites):
    def test_o_site_vem_do_endereco_e_a_captura_guarda_o_dominio_e_a_versao_da_lista(self):
        self.criar_sites()
        self.mudar('adicionar', 'site-d.exemplo.gov.br')
        baixar = baixador()
        resposta = fontes_web.capturar(self.root, 'web', 'https://site-b.exemplo.gov.br/noticia?id=3', _baixar_fn=baixar)
        self.assertEqual(baixar.chamadas, [('https://site-b.exemplo.gov.br/noticia?id=3', 'site-b.exemplo.gov.br')])
        captura = resposta['captura']
        self.assertEqual((captura['dominio_permitido'], captura['versao_dos_sites']), ('site-b.exemplo.gov.br', 2))
        listado = fontes_web.listar(self.root, 'web')
        self.assertEqual([(c['id'], c['dominio_permitido'], c['versao_dos_sites']) for c in listado['capturas']], [('W001', 'site-b.exemplo.gov.br', 2)])
        self.assertEqual({s['dominio']: s['capturas'] for s in listado['sites']}, {'site-a.exemplo.gov.br': 0, 'site-b.exemplo.gov.br': 1, 'site-c.exemplo.gov.br': 0, 'site-d.exemplo.gov.br': 0})
        self.assertEqual(fontes_web.abrir(self.root, 'web', 'W001')['captura']['dominio_permitido'], 'site-b.exemplo.gov.br')

    def test_o_que_nao_e_exatamente_um_site_da_lista_e_recusado_com_a_lista_na_frase(self):
        self.criar_sites(['a.exemplo.gov.br', 'b.exemplo.gov.br'])
        baixar = baixador(); antes = self.manifesto_bytes()
        for url in ('https://www.a.exemplo.gov.br/x', 'https://sub.b.exemplo.gov.br/x', 'https://exemplo.gov.br/x', 'https://c.exemplo.gov.br/x', 'https://a.exemplo.gov.br.outro.com/x',
                    'https://c.exemplo.gov.br#a.exemplo.gov.br'):
            with self.subTest(url):
                with self.assertRaises(fontes_web.DominioRecusado) as erro:
                    fontes_web.capturar(self.root, 'web', url, _baixar_fn=baixar)
                self.assertIn('Este caso só permite estes sites: a.exemplo.gov.br, b.exemplo.gov.br.', str(erro.exception))
        with self.assertRaisesRegex(ValueError, 'usuário ou senha'):
            fontes_web.capturar(self.root, 'web', 'https://a.exemplo.gov.br@c.exemplo.gov.br/x', _baixar_fn=baixar)
        with self.assertRaisesRegex(ValueError, 'https://'):
            fontes_web.capturar(self.root, 'web', 'http://a.exemplo.gov.br/x', _baixar_fn=baixar)
        with self.assertRaisesRegex(ValueError, 'Porta inválida'):
            fontes_web.capturar(self.root, 'web', 'https://a.exemplo.gov.br:8443/x', _baixar_fn=baixar)
        self.assertEqual((baixar.chamadas, self.manifesto_bytes()), ([], antes), 'nenhuma rede, nada gravado')

    def test_com_um_site_so_a_frase_e_a_de_sempre(self):
        self.criar_sites(['a.exemplo.gov.br'])
        with self.assertRaisesRegex(fontes_web.DominioRecusado, r'^Domínio recusado: b\.exemplo\.gov\.br\. Este caso só permite a\.exemplo\.gov\.br\.$'):
            fontes_web.capturar(self.root, 'web', 'https://b.exemplo.gov.br/x', _baixar_fn=baixador())

    def test_o_site_que_sai_da_lista_durante_a_captura_derruba_a_captura_e_nada_e_gravado(self):
        self.criar_sites(['a.exemplo.gov.br', 'b.exemplo.gov.br'])
        baixar = baixador()

        def baixar_e_remover(url, dominio):
            self.mudar('remover', 'a.exemplo.gov.br')   # outra pessoa (o dono) tira o site enquanto a página vem
            return baixar(url, dominio)
        with self.assertRaisesRegex(ValueError, 'A lista de sites do caso mudou durante a captura'):
            fontes_web.capturar(self.root, 'web', 'https://a.exemplo.gov.br/x', _baixar_fn=baixar_e_remover)
        self.assertEqual(ler_json(self.root / 'casos/web/manifesto.json').get('capturas_web', []), [])
        self.assertEqual(list((self.root / 'casos/web/fontes_web').glob('W*')) if (self.root / 'casos/web/fontes_web').exists() else [], [])

    def test_o_site_removido_enquanto_a_pagina_vem_para_a_captura_no_proximo_salto_sem_nova_conexao(self):
        """B1 da Coruja: o dono tira o site durante o primeiro salto; o redirecionamento para /meio e /depois não acontece."""
        self.criar_sites(['a.exemplo.gov.br', 'b.exemplo.gov.br'])
        conexoes, resolvidos = [], []
        teste = self

        class Conexao:
            sock = None

            def __init__(self, host, porta, ip, tempo):
                conexoes.append((host, porta, ip))

            def request(self, metodo, alvo, headers=None):
                if len(conexoes) == 1:
                    teste.mudar('remover', 'a.exemplo.gov.br')   # o dono remove o site enquanto a primeira resposta vem

            def getresponse(self):
                return _Resposta(302, 'https://a.exemplo.gov.br/meio' if len(conexoes) == 1 else 'https://a.exemplo.gov.br/depois')

            def close(self):
                pass

        def resolver(host, porta):
            resolvidos.append(host)
            return '93.184.216.34'
        with mock.patch.object(fontes_web, 'resolver', resolver), mock.patch.object(fontes_web, '_HTTPSFixada', Conexao):
            with self.assertRaisesRegex(ValueError, 'A lista de sites do caso mudou durante a captura'):
                fontes_web.capturar(self.root, 'web', 'https://a.exemplo.gov.br/inicio')
        self.assertEqual((len(conexoes), resolvidos), (1, ['a.exemplo.gov.br']), 'o segundo salto nem resolveu o nome')
        manifesto = ler_json(self.root / 'casos/web/manifesto.json')
        self.assertEqual((manifesto.get('capturas_web', []), [s['dominio'] for s in manifesto['fontes_web']['sites']]), ([], ['b.exemplo.gov.br']))
        pasta = self.root / 'casos/web/fontes_web'
        self.assertEqual(list(pasta.glob('W*')) if pasta.exists() else [], [])

    def test_o_manifesto_ilegivel_durante_a_captura_tambem_a_para(self):
        self.criar_sites(['a.exemplo.gov.br'])
        resolvidos = []

        def resolver(host, porta):
            resolvidos.append(host)
            (self.root / 'casos/web/manifesto.json').write_text('{ quebrado', encoding='utf-8')
            return '93.184.216.34'
        conexao = mock.Mock(sock=None)
        conexao.getresponse.return_value = _Resposta(302, 'https://a.exemplo.gov.br/depois')
        with mock.patch.object(fontes_web, 'resolver', resolver), mock.patch.object(fontes_web, '_HTTPSFixada', return_value=conexao):
            with self.assertRaises(ValueError):
                fontes_web.capturar(self.root, 'web', 'https://a.exemplo.gov.br/inicio')
        self.assertEqual(resolvidos, ['a.exemplo.gov.br'])

    def test_as_capturas_de_um_site_removido_continuam_no_caso_listadas_e_entram_na_rodada_seguinte(self):
        self.criar_sites(['127.0.0.1', 'outro.exemplo.gov.br'])
        fontes_web.capturar(self.root, 'web', self.base + '/pagina')
        self.mudar('remover', '127.0.0.1')
        listado = fontes_web.listar(self.root, 'web')
        self.assertEqual([s['dominio'] for s in listado['sites']], ['outro.exemplo.gov.br'])
        (removido,) = listado['removidos']
        self.assertEqual((removido['dominio'], removido['capturas'], removido['removido_por'], removido['versao']), ('127.0.0.1', 1, 'Dona Ana', 2))
        self.assertEqual([(c['id'], c['dominio_permitido']) for c in listado['capturas']], [('W001', '127.0.0.1')])
        self.assertIn('Texto extraído', fontes_web.abrir(self.root, 'web', 'W001')['aviso'])
        manifesto = ler_json(self.root / 'casos/web/manifesto.json')
        self.assertEqual(len(list(fontes_web.arquivos_web(self.root, manifesto))), 3, 'a captura continua conferível (conteúdo, texto e captura.json)')
        # a rodada seguinte congela a captura do site removido, com a lista que valia
        run = criar_rodada(self.root, 'R001', 'Qual o valor do contrato?', caso='web')
        record = ler_json(run / 'registro.json')
        self.assertEqual((record['capturas_web_congeladas'], record['sites'], record['versao_dos_sites']), (1, ['outro.exemplo.gov.br'], 2))
        self.assertEqual({h['documento_id'] for h in pesquisar(self.root, 'web', 'R001', 'valor global')['resultados']}, {'W001'})
        with self.assertRaisesRegex(fontes_web.DominioRecusado, 'só permite'):
            fontes_web.capturar(self.root, 'web', self.base + '/pagina')   # remover só impede captura nova

    def test_captura_adulterada_para_fora_da_lista_e_recusada(self):
        self.criar_sites(['127.0.0.1', 'outro.exemplo.gov.br'])
        fontes_web.capturar(self.root, 'web', self.base + '/pagina')
        caminho = self.root / 'casos/web/manifesto.json'
        manifesto = ler_json(caminho)
        for nome, mudar in {'domínio que nunca foi da lista': lambda c: c.update(dominio_permitido='intruso.exemplo.gov.br'),
                            'endereço de outro site': lambda c: c.update(url_final='https://outro.exemplo.gov.br/x')}.items():
            with self.subTest(nome):
                copia = deepcopy(manifesto)
                mudar(copia['capturas_web'][0])
                with self.assertRaisesRegex(ValueError, 'fora do modo/domínio'):
                    list(fontes_web.arquivos_web(self.root, copia))

    def test_isolamento_a_lista_de_uma_apuracao_nao_vale_para_outra(self):
        self.criar_sites(['a.exemplo.gov.br'], caso='um')
        self.criar_sites(['b.exemplo.gov.br'], caso='dois')
        with self.assertRaises(fontes_web.DominioRecusado):
            fontes_web.capturar(self.root, 'um', 'https://b.exemplo.gov.br/x', _baixar_fn=baixador())
        fontes_web.capturar(self.root, 'dois', 'https://b.exemplo.gov.br/x', _baixar_fn=baixador())
        self.mudar('adicionar', 'c.exemplo.gov.br', caso='um')
        self.assertEqual([s['dominio'] for s in fontes_web.listar(self.root, 'dois')['sites']], ['b.exemplo.gov.br'])
        self.assertEqual((self.bloco('dois')['versao_dos_sites'], fontes_web.listar(self.root, 'um')['capturas']), (1, []))
        with self.assertRaisesRegex(ValueError, 'Identificador de caso inválido'):
            fontes_web.mudar_sites(self.root, '../um', 'adicionar', 'x.exemplo.gov.br', anterior_versao=1, conta=DONO)


    def test_o_dossie_mostra_o_site_e_a_versao_da_lista_de_cada_captura(self):
        import dossie
        import dossie_pdf
        self.criar_sites(['a.exemplo.gov.br', 'b.exemplo.gov.br'])
        self.mudar('adicionar', 'c.exemplo.gov.br')
        fontes_web.capturar(self.root, 'web', 'https://c.exemplo.gov.br/x', _baixar_fn=baixador())
        manifesto = ler_json(self.root / 'casos/web/manifesto.json')
        captura = dossie._contexto(self.root, 'web', manifesto)['capturas']['W001']
        self.assertEqual((captura['dominio'], captura['versao_dos_sites']), ('c.exemplo.gov.br', 2))
        self.assertEqual(dossie_pdf._do_site(captura), ' site c.exemplo.gov.br, lista de sites v2')
        self.assertEqual(dossie_pdf._do_site({'dominio': 'antigo.exemplo.gov.br', 'versao_dos_sites': None}, ' · '), ' · site antigo.exemplo.gov.br', 'captura antiga: sem versão')
        self.assertEqual(dossie_pdf._do_site({}), '')


class _Resposta:
    def __init__(self, status, local=None):
        self.status, self._local = status, local
        self.msg = mock.Mock(get_content_type=lambda: 'text/html', get_content_charset=lambda: 'utf-8')

    def getheader(self, nome, padrao=None):
        return self._local if nome == 'Location' else padrao

    def getheaders(self):
        return []


class RedePorSiteTest(unittest.TestCase):
    """Cada proteção de rede vale para cada site da lista (o 1º, o 2º e o 10º), sem rede de verdade."""
    DOMINIOS = [f'site{i}.exemplo.gov.br' for i in range(10)]

    def test_cada_site_recusa_o_endereco_interno_depois_da_resolucao_do_nome(self):
        for dominio in (self.DOMINIOS[0], self.DOMINIOS[1], self.DOMINIOS[9]):
            for ip in ('10.0.0.5', '127.0.0.1', '169.254.169.254', '192.168.1.1', '::1', 'fd00::1', '64:ff9b::a00:1'):
                with self.subTest(dominio=dominio, ip=ip), mock.patch.object(fontes_web.socket, 'getaddrinfo', return_value=[(0, 0, 0, '', (ip, 443))]):
                    with self.assertRaises(fontes_web.EnderecoRecusado):
                        fontes_web._baixar(f'https://{dominio}/x', dominio)

    def test_um_nome_que_resolve_para_publico_e_interno_e_recusado_em_cada_site(self):
        for dominio in (self.DOMINIOS[1], self.DOMINIOS[9]):
            with self.subTest(dominio), mock.patch.object(fontes_web.socket, 'getaddrinfo', return_value=[(0, 0, 0, '', ('93.184.216.34', 443)), (0, 0, 0, '', ('10.0.0.9', 443))]):
                with self.assertRaises(fontes_web.EnderecoRecusado):
                    fontes_web._baixar(f'https://{dominio}/x', dominio)

    def test_o_redirecionamento_para_outro_site_da_lista_e_recusado_cada_salto_fica_no_mesmo_site(self):
        for origem, destino in ((self.DOMINIOS[0], self.DOMINIOS[1]), (self.DOMINIOS[1], self.DOMINIOS[9]), (self.DOMINIOS[9], self.DOMINIOS[0])):
            conexao = mock.Mock(sock=None)
            conexao.getresponse.return_value = _Resposta(302, f'https://{destino}/dentro')
            with self.subTest(origem=origem, destino=destino), mock.patch.object(fontes_web, 'resolver', return_value='93.184.216.34'), \
                    mock.patch.object(fontes_web, '_HTTPSFixada', return_value=conexao):
                with self.assertRaisesRegex(fontes_web.DominioRecusado, f'Domínio recusado: {destino}'):
                    fontes_web._baixar(f'https://{origem}/x', origem)

    def test_o_redirecionamento_para_http_ou_ip_interno_e_recusado_em_cada_site(self):
        for dominio in (self.DOMINIOS[1], self.DOMINIOS[9]):
            for destino in (f'http://{dominio}/x', 'https://169.254.169.254/latest', f'https://{dominio}:8443/x'):
                conexao = mock.Mock(sock=None)
                conexao.getresponse.return_value = _Resposta(302, destino)
                with self.subTest(dominio=dominio, destino=destino), mock.patch.object(fontes_web, 'resolver', return_value='93.184.216.34'), \
                        mock.patch.object(fontes_web, '_HTTPSFixada', return_value=conexao):
                    with self.assertRaises(ValueError):
                        fontes_web._baixar(f'https://{dominio}/x', dominio)

    def test_a_conexao_fixa_no_endereco_conferido_do_site_pedido(self):
        for dominio in (self.DOMINIOS[1], self.DOMINIOS[9]):
            conexao = mock.Mock(sock=None)
            conexao.getresponse.return_value = _Resposta(404)
            with self.subTest(dominio), mock.patch.object(fontes_web, 'resolver', return_value='93.184.216.34') as resolve, \
                    mock.patch.object(fontes_web, '_HTTPSFixada', return_value=conexao) as classe:
                with self.assertRaisesRegex(ValueError, '404'):
                    fontes_web._baixar(f'https://{dominio}/x', dominio)
                resolve.assert_called_once_with(dominio, 443)
                self.assertEqual(classe.call_args.args[:3], (dominio, 443, '93.184.216.34'), 'o nome do site e o IP conferido, não outro')

    def test_a_escolha_do_site_e_so_pelo_host_exato(self):
        escolher = fontes_web.conferir_url_nos_sites
        self.assertEqual(escolher('https://site9.exemplo.gov.br/a?b=1', self.DOMINIOS), ('https://site9.exemplo.gov.br/a?b=1', 'site9.exemplo.gov.br'))
        self.assertEqual(escolher('https://SITE1.Exemplo.gov.br./a', self.DOMINIOS)[1], 'site1.exemplo.gov.br')
        for ruim in ('https://site10.exemplo.gov.br/a', 'https://exemplo.gov.br/a', 'https://x.site1.exemplo.gov.br/a', '', None, 'ftp://site1.exemplo.gov.br/a'):
            with self.subTest(ruim), self.assertRaises(ValueError):
                escolher(ruim, self.DOMINIOS)


if __name__ == '__main__':
    unittest.main()
