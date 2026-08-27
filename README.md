# NYRA Voice Satellite

## Descrição

O NYRA Voice Satellite é um front-end de voz local para Windows. Ele captura áudio, aplica processamento digital, detecta fala, transcreve em português e envia turnos estruturados para a NYRA por HTTP e WebSocket.

Este é um projeto separado da aplicação principal. A integração usa apenas contratos locais documentados e não acessa internamente o runtime da NYRA.

## Objetivo

Oferecer uma estação de voz desktop local-first, com controles explícitos de escuta, diagnóstico honesto e isolamento de turnos, sem persistir áudio ou transcrições por padrão.

## Arquitetura

Fluxo principal:

    entrada WASAPI
      → seleção de canal e conversão para mono
      → resample para 16 kHz float32
      → DSP configurável
      → Silero VAD
      → endpointing
      → Faster-Whisper
      → contrato nyra.voice.v1
      → backend local da NYRA

SoundCard/WASAPI é o caminho primário de captura; sounddevice/PortAudio é o fallback disponível. A conexão padrão usa 127.0.0.1, que representa o próprio computador, não um serviço remoto.

Detalhes: [docs/architecture.md](docs/architecture.md).

## Principais recursos

- captura contínua de áudio no Windows;
- resample polifásico para 16 kHz mono;
- medição RMS/clipping e cadeia DSP configurável;
- Silero VAD por ONNX Runtime e endpointing com pre-roll;
- Faster-Whisper com padrão CPU/int8;
- modos Always Listening, Wake Word e Push-to-Talk;
- contrato nyra.voice.v1 sobre HTTP e WebSocket;
- heartbeat, reconnect com backoff, deduplicação e isolamento por turn_id;
- supressão de self-listening enquanto a NYRA fala;
- Voice Processor Bridge local em 127.0.0.1:8977;
- interface PySide6, tray, close-to-tray e instância única;
- diagnósticos, métricas e support bundle sanitizado.

AEC não possui backend funcional comprovado nesta versão e permanece desativado.

## Requisitos

- Windows 10 ou 11;
- Python 3.10, 3.11 ou 3.12;
- backend da NYRA disponível localmente para conversa integrada;
- microfone ou endpoint de entrada compatível com WASAPI;
- acesso à internet apenas quando for necessário baixar modelos locais pela primeira vez.

## Instalação para desenvolvimento

    cd <NYRA_VOICE_SATELLITE_ROOT>
    py -3.11 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install --upgrade pip
    .\.venv\Scripts\python.exe -m pip install -r requirements\base.txt -r requirements\optional.txt

Copie config/settings.example.json para config/settings.local.json somente se precisar de overrides locais. O arquivo local é ignorado pelo Git.

## Como iniciar

Interface gráfica e tray:

    .\.venv\Scripts\python.exe -m app.main

Diagnóstico de bootstrap:

    .\.venv\Scripts\python.exe -m app.main --check

Execução headless por 30 segundos sem enviar transcrições:

    .\.venv\Scripts\python.exe -m app.main --listen 30 --no-send

## Configuração de áudio

Os defaults versionados ficam em config/default.json. Overrides da máquina ficam em config/settings.local.json e variáveis NYVS_. A seleção de entrada e saída usa identificadores locais e nunca deve ser publicada.

Perfis disponíveis:

- low_latency: frames menores e beam reduzido;
- balanced: padrão equilibrado;
- max_quality: endpointing mais longo e noise suppression básico habilitado.

O backend primário é SoundCard/WASAPI em modo compartilhado. sounddevice fornece fallback quando aplicável. O áudio é convertido para mono float32 e reamostrado para 16 kHz antes de VAD/STT.

## Conexão com a NYRA

Por padrão:

- HTTP: http://127.0.0.1:8000;
- WebSocket: ws://127.0.0.1:8000/api/ws;
- chat: POST /api/chat;
- health: GET /api/health.

O supervisor WebSocket cria uma sessão nova ao reconectar, usa backoff configurável e monitora a conexão com heartbeat. Respostas antigas ou pertencentes a outro turn_id são descartadas.

## Contrato `nyra.voice.v1`

Cada utterance recebe um turn_id novo. O transcript final é enviado a /api/chat com message, synthesize e turn_id. O WebSocket recebe estados e respostas da NYRA.

O handshake envia identidade, versão do protocolo, session_id e capabilities reais. Servidores antigos que não respondem hello_ack continuam compatíveis após o CONNECTED inicial. Respostas duplicadas recebidas por HTTP e WebSocket são exibidas uma única vez.

Veja [docs/nyra-integration.md](docs/nyra-integration.md).

## Voice Processor Bridge

O bridge HTTP local expõe o estado do processador de voz para a NYRA em:

    http://127.0.0.1:8977/health

Ele inicia automaticamente quando enabled e auto_start estão ativos. A interface permite iniciar, parar, reiniciar e testar o bridge. Se estiver offline, fallback_internal mantém o processamento interno da NYRA disponível.

O bind padrão é loopback. Allow LAN exige habilitação explícita; esta versão não deve ser exposta em rede não confiável.

## Modos de escuta

- always_listening: transcrições elegíveis seguem automaticamente;
- wake_word: exige a palavra configurada ou uma janela de follow-up válida;
- push_to_talk: somente envia enquanto o botão estiver pressionado.

## Push-to-Talk

O botão Push to Talk da janela funciona no modo hold-to-talk: pressionar ativa o gate e soltar o desativa. A ação equivalente no menu do tray é informativa e permanece desabilitada para não simular um controle que exige hold.

## Wake Word

A versão inclui fallback por palavra-chave na transcrição e suporte opcional a um modelo customizado do openWakeWord. Nenhum modelo Wake Word específico da NYRA é distribuído. Sem modelo customizado, o estado é informado honestamente e o fallback textual continua disponível conforme a configuração.

## Tray

A aplicação oferece abrir janela, ligar/desligar escuta, mute, reconnect e sair. Fechar a janela oculta a aplicação no tray; Sair encerra os serviços. Um mutex do Windows impede múltiplas instâncias e tenta focar a janela já existente.

## Diagnósticos

A aba Diagnósticos mostra health, dispositivos e métricas do pipeline. O support bundle gerado contém configuração sanitizada e diagnóstico, nunca áudio ou secrets por design. Mesmo assim, revise qualquer bundle antes de compartilhá-lo.

## Build

O empacotamento usa PyInstaller onedir:

    .\.venv\Scripts\python.exe -m PyInstaller --noconfirm NYRA-Voice-Satellite.spec

O build exige dependências e modelos locais esperados pelo arquivo spec. dist, build, _internal, modelos e executáveis não fazem parte deste repositório nem desta release source-only.

## Testes

Suíte unitária:

    .\.venv\Scripts\python.exe -m pytest tests -q

Import/compile:

    .\.venv\Scripts\python.exe -m compileall -q app

Os testes de contrato e bridge podem ser executados isoladamente:

    .\.venv\Scripts\python.exe -m pytest tests\test_voice_v1_contract.py tests\test_voice_bridge.py -q

Testes que exigem microfone físico ou backend da NYRA são manuais ou dependem do ambiente.

## Privacidade

Áudio bruto e persistência de transcrições ficam desligados por padrão. settings.local.json, logs, support bundles, modelos, caches e dados de runtime são locais e ignorados pelo Git. O projeto não exige nuvem para operar depois que as dependências e modelos estão disponíveis localmente.

Leia [docs/privacy.md](docs/privacy.md) e [SECURITY.md](SECURITY.md).

## Limitações

- AEC está indisponível por falta de backend Windows comprovado.
- Noise suppression usa um spectral gate básico quando habilitado; RNNoise/DeepFilterNet não são garantidos.
- Faster-Whisper usa CPU/int8 por padrão; esta release não declara aceleração GPU validada.
- Wake Word neural exige modelo customizado não incluído.
- A qualidade e latência dependem do microfone, drivers, CPU e modelo STT.
- A conversa integrada depende do backend local da NYRA.
- O pacote PyInstaller onedir não é distribuído nesta release.

## Estrutura do projeto

- app/: captura, DSP, fala, protocolo, bridge, diagnósticos e UI;
- tests/: testes unitários e de contrato;
- config/: defaults e exemplo sanitizado;
- requirements/: dependências base e opcionais;
- scripts/: probes, fixtures artificiais e ferramentas de validação;
- docs/: arquitetura, integração, privacidade e desempenho;
- arquivos .spec: fonte de empacotamento PyInstaller.

## Licença

Distribuído sob a licença MIT. Consulte [LICENSE](LICENSE).
