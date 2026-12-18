"""Respostas com arquivo: exportações do caderno e das tabelas e originais conferidos.

Separado de ``interface_pesquisa``. Nenhum caminho vem do cliente: cada original é resolvido
pelo módulo dono do registro (caderno, diligências, apuração) ou pela passagem/evidência já
validada por ``executar``. Trava de cadastro (``cadastro_lock`` da Mesa): os bytes saem do
disco dentro dela e o envio ao navegador corre sempre fora dela, para que um cliente lento não
pare cadastro, gestão, lixeira e tudo que passa por ``executar``.

- ``apuracao-original``, ``diligencias-original`` e ``caderno-original``: resolvem, validam e
  leem o original dentro da trava; enviam fora.
- ``original`` e ``achados-original``: ``executar`` valida a passagem ou a evidência dentro da
  trava e ``_ler_original`` lê o arquivo ainda dentro dela; ``_enviar_original`` envia fora.
- Exportações: o caderno só lê o estado dentro da trava e converte fora; a tabela monta o CSV
  dentro dela. O envio corre fora.
- ``apuracao-exportar-inteira`` (PROD-08, ``exportar_caso``): o ZIP da apuração inteira é montado
  num arquivo temporário em disco sob a trava **compartilhada** (só lê; pode levar segundos: as
  outras leituras seguem, a gestão e o cadastro esperam) e enviado fora dela, em blocos, pelo
  ``_send_pedacos`` (o cliente que para de ler é envio interrompido, não falha interna; R1 da
  Coruja no 20577e64). O temporário some ao fechar, entregue ou não. No máximo
  ``exportar_caso.VAGAS`` ao mesmo tempo, da montagem ao fim do envio (B1 da Coruja no 20577e64).

Ler dentro da trava garante que a exclusão definitiva (que corre na mesma trava) não apaga nem
troca o arquivo entre a validação e a leitura.
"""
from __future__ import annotations

import os
import tempfile

from comum import dentro, pedido
import apuracao
import caderno
import diligencias
import dossies
import fonte_protegida
import recibo_da_rodada
import exportar_apuracao
import exportar_caso
import rotas_dossie
import rotas_tabelas
from rotas_evidencia import _caso
from indice_sqlite import caminho_rodada

ORIGINAIS = ('apuracao-original', 'diligencias-original', 'caderno-original')
# The total deadline of a download sent in pieces (Handler._send_pedacos; note of the Coruja on 06dbb272): the time to send it at
# PISO_DO_ENVIO plus FOLGA_DO_ENVIO. PISO_DO_ENVIO is 128 KiB/s, about 1 Mbit/s, a slow connection that is still a person downloading;
# the 10 min of FOLGA_DO_ENVIO cover a pause of the network. A 512 MB package: 4096 s + 600 s, 78 min (before, up to 8 h and a half at
# 17 KB/s, holding an export slot). Who reads slower than that sees the download cut, as when the connection drops, and asks again.
PISO_DO_ENVIO = 128 * 1024
FOLGA_DO_ENVIO = 600


def prazo_do_envio(tamanho: int) -> float:
    """Seconds for a download of ``tamanho`` bytes (see PISO_DO_ENVIO)."""
    return FOLGA_DO_ENVIO + tamanho / PISO_DO_ENVIO


INTEIRA = 'apuracao-exportar-inteira'  # PROD-08: a apuração inteira num ZIP (só o dono, por enquanto: autorizacao.MATRIZ)
OPERACOES = ('apuracao-exportar', INTEIRA, rotas_tabelas.EXPORTAR, *ORIGINAIS, *rotas_dossie.BAIXAR)
# Answered by ``executar`` with a validated passage or evidence; the file goes out here.
ORIGINAIS_PASSAGEM = ('original', 'achados-original')


class RotasDownloads:
    """Mixin of the request handler: uses its ``_send``, ``_chave_originais`` and ``server``."""

    def _baixar(self, operation, data, principal):
        """Always answers with the file (exceptions go to the caller's error responses)."""
        if operation == 'apuracao-exportar':
            with self.server.cadastro_lock:
                state = fonte_protegida.ocultar(self.server.root, data.get('caso'), apuracao.listar(self.server.root, data.get('caso')))
            content, mime = exportar_apuracao.exportar(state, data.get('formato'))
            self._send(200, content, mime, {'Content-Disposition': f'attachment; filename="caderno.{data["formato"]}"'})
        elif operation == rotas_tabelas.EXPORTAR:
            with self.server.cadastro_lock:
                name, content = rotas_tabelas.exportar(self.server.root, data, casos=principal['casos'])
            self._send(200, content, 'text/csv; charset=utf-8',
                       {'Content-Disposition': f'attachment; filename="{name}"'})
        elif operation in ORIGINAIS:
            with self.server.cadastro_lock:
                if operation == 'apuracao-original':
                    path, content = apuracao.conteudo_do_original(self.server.root, data)
                else:
                    if operation == 'diligencias-original':
                        path = diligencias.original_resposta(self.server.root, data)
                    else:
                        path = (caderno.original_registro(self.server.root, data) if data.get('registro_id')
                                else caderno.original_documento(self.server.root, data))
                    content = path.read_bytes()
            self._send(200, content, 'application/octet-stream',
                       {'Content-Disposition': f'attachment; filename="original{path.suffix}"'})
        elif operation in rotas_dossie.BAIXAR:
            if not isinstance(data, dict) or set(data) - {'caso', 'id', 'arquivo'}:
                raise ValueError('Campos inválidos no pedido do arquivo do dossiê.')
            with self.server.cadastro_lock:  # valida dentro da trava; confere o hash e envia fora dela
                caso = _caso(self.server.root, data.get('caso'), principal['casos'])
                localizado = dossies.localizar(self.server.root, caso, data.get('id'), data.get('arquivo'),
                                               rotas_dossie.VERSAO_DO_DOWNLOAD[operation])
            # Em pedaços (o pacote vai até 512 MB; antes ia inteiro para a memória a cada download): o conferir lê o hash em pedaços
            # e, se não bate, dá a resposta de erro normal, antes de qualquer cabeçalho; o pedacos relê e confere outra vez enquanto
            # envia, e segura o último pedaço até o hash bater (formato combinado com o Prumo, 04/12/2026).
            conferido = dossies.conferir(localizado)
            self._send_pedacos(200, dossies.pedacos(conferido), conferido['bytes'], conferido['mime'],
                               {'Content-Disposition': f'attachment; filename="{conferido["nome"]}"'},
                               prazo=prazo_do_envio(conferido['bytes']))
        elif operation == INTEIRA:
            if not isinstance(data, dict) or set(data) - {'caso'}:
                raise ValueError('Campos inválidos no pedido da exportação da apuração.')
            # A vaga antes do temporário e até o fim do envio: sem vaga, a recusa sai na hora, sem disco nem trava (B1 da Coruja no 20577e64).
            with exportar_caso.vaga(), tempfile.TemporaryFile() as arquivo:  # em disco (TMPDIR; no contêiner, o volume tmp_vlado), apagado ao fechar
                with self.server.cadastro_lock.leitura(), pedido():
                    caso = _caso(self.server.root, data.get('caso'), principal['casos'])
                    nome = exportar_caso.montar(self.server.root, caso, arquivo)['nome']
                tamanho = os.fstat(arquivo.fileno()).st_size
                self._send_pedacos(200, exportar_caso.pedacos(arquivo), tamanho, 'application/zip',
                                   {'Content-Disposition': f'attachment; filename="{nome}"'}, prazo=prazo_do_envio(tamanho))
        else:
            raise ValueError('Operação de arquivo desconhecida.')

    def _ler_original(self, operation, data, result):
        """Bytes of the original of a validated passage; the caller still holds the cadastro lock."""
        # Resolve only the original returned by a validated passage, never a client path.
        run = caminho_rodada(self.server.root, data['caso'], data['rodada'])
        fonte = result['evidencia' if operation == 'achados-original' else 'passagem']
        # the round's receipt goes swept, as by the conversation's route (B2 of the Coruja on 3869d07a)
        return recibo_da_rodada.para_entregar(self.server.root, data['caso'], fonte.get('documento_id'),
                                              dentro(run, fonte['original']).read_bytes())

    def _enviar_original(self, operation, data, content, principal):
        """Send bytes read by ``_ler_original``, outside the cadastro lock."""
        if operation == 'achados-original':  # recorded before sending: the next save may race the download
            self.server.registrar_original(self._chave_originais(principal, data), data['evidencia_id'])
        self._send(200, content, 'application/octet-stream',
                   {'Content-Disposition': 'attachment; filename="original.bin"'})
