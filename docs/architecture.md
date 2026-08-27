# Arquitetura do NYRA Voice Satellite

## Visão geral

O Satellite é um processo desktop separado que transforma áudio local em turnos de conversa para a NYRA. A arquitetura mantém captura, DSP, detecção de fala, transcrição, transporte, bridge, diagnóstico e UI em módulos distintos.

    WASAPI / entrada
      → captura em frames
      → downmix mono
      → resample para 16 kHz
      → DSP
      → Silero VAD
      → endpointing
      → Faster-Whisper
      → nyra.voice.v1
      → backend NYRA

## Captura e fallback

app/audio/capture.py usa SoundCard como caminho WASAPI primário. Quando esse caminho não está disponível, o projeto pode usar sounddevice/PortAudio como fallback. A enumeração e o health expõem falhas reais; nenhum dispositivo é inventado.

A captura trabalha em thread dedicada e publica frames no pipeline. Trocas ou falhas de dispositivo são contabilizadas nos diagnósticos.

## Resample e DSP

O áudio é convertido para mono float32 e reamostrado por scipy.signal.resample_poly para a taxa alvo de 16 kHz. A cadeia DSP inclui DC blocker, high-pass e limiter, com noise suppression por spectral gate, AGC e noise gate opcionais.

AEC permanece desativado porque não há backend Windows comprovado nesta versão. A configuração não transforma essa capability em READY artificialmente.

## VAD e endpointing

Silero VAD roda por ONNX Runtime em frames compatíveis com 16 kHz. O modelo é um artefato local e não é versionado. O endpointing mantém pre-roll, histerese, janela de silêncio e limite máximo de utterance para formar segmentos completos.

## STT

Faster-Whisper transcreve segmentos finalizados. O padrão público é CPU/int8 e idioma português. Modelo, beam e perfil são configuráveis. Os modelos são baixados/armazenados localmente e ficam fora do Git.

Partials são eventos limitados para a UI; apenas o transcript final pode abrir um turno na NYRA.

## Modos e self-listening

O pipeline aplica um dos modos:

- always_listening;
- wake_word;
- push_to_talk.

Wake Word pode usar um modelo customizado do openWakeWord; sem ele, existe fallback pela transcrição. Durante SPEAKING, suppress_during_speaking evita reenviar a própria voz da NYRA, exceto quando Wake Word ou PTT autorizam um novo turno.

## Transporte nyra.voice.v1

O transcript final segue por POST /api/chat. Estados e respostas chegam por WebSocket /api/ws. Cada utterance recebe turn_id próprio; respostas com outro turn_id são descartadas.

O WebSocket envia hello com protocol, protocol_version, satellite_version, satellite_id, session_id e capabilities reais. Heartbeat mede RTT. Em desconexão, o supervisor cria session_id novo e reconecta com backoff entre os limites configurados.

A resposta pode chegar pelo HTTP e pelo WebSocket. ResponseDedup combina turn_id e texto normalizado para exibi-la apenas uma vez.

## Voice Processor Bridge

O bridge é um servidor HTTP separado dentro do mesmo processo:

    http://127.0.0.1:8977/health

127.0.0.1 é o loopback do próprio host. A NYRA consulta esse endpoint para conhecer health e capabilities do Satellite. O bridge não é um serviço cloud e não recebe transcripts pelo contrato atual.

Bind fora de loopback é rejeitado enquanto allow_lan estiver falso. Allow LAN é opt-in explícito e deve ser usado somente em rede confiável, com proteção adicional do operador.

Quando o bridge está indisponível, fallback_internal permite que a NYRA continue usando seu processamento interno.

## Turn isolation, reconnect e deduplicação

- turn_id novo para cada utterance;
- descarte de resposta stale;
- session_id novo em cada conexão;
- reconnect com backoff;
- heartbeat periódico;
- deduplicação HTTP/WS;
- barge-in estruturado pelo mesmo protocolo.

Esses mecanismos isolam turnos e evitam repetir respostas sem tratar texto livre como controle.

## UI e tray

A interface PySide6 compõe abas de status, áudio, voz, conexão e diagnósticos. O tray oferece abrir, listening, mute, reconnect e sair. PTT exige hold na janela e, por isso, sua ação no tray fica desabilitada.

Fechar a janela aplica close-to-tray. Sair executa shutdown dos serviços. Um mutex nomeado do Windows implementa single instance e tenta focar a janela existente.

## Dados e paths

Em desenvolvimento, a raiz é resolvida a partir do pacote app. No PyInstaller onedir, a raiz é o diretório do executável. config/settings.local.json, data, models, cache, logs e support bundles são mutáveis e nunca fazem parte do snapshot público.

## Limitações arquiteturais

- AEC: UNAVAILABLE;
- noise suppression avançado: não garantido;
- aceleração GPU do STT: não validada nesta release;
- modelo neural de Wake Word: fornecido pelo operador, não incluído;
- integração conversacional: depende do backend local da NYRA.
