# Integração com a NYRA

## Endpoints locais

| Necessidade | Contrato |
| --- | --- |
| Health | GET http://127.0.0.1:8000/api/health |
| Enviar transcript final | POST http://127.0.0.1:8000/api/chat |
| Receber estados e respostas | ws://127.0.0.1:8000/api/ws |
| Health do Voice Processor Bridge | GET http://127.0.0.1:8977/health |

127.0.0.1 identifica o próprio computador. Nenhum desses defaults representa serviço cloud ou host remoto.

## POST /api/chat

Payload:

    {
      "message": "Nyra, verifica o estado",
      "synthesize": true,
      "turn_id": "turn_1a2b3c4d5e6f"
    }

turn_id usa o formato turn_ seguido por 8 a 64 caracteres hexadecimais. O Satellite gera um identificador novo por utterance e rejeita resposta que pertença a outro turno.

## WebSocket /api/ws

Após CONNECTED, o Satellite envia hello do contrato nyra.voice.v1. O payload inclui versão do protocolo, versão do Satellite, satellite_id, session_id e capabilities reais.

Eventos da NYRA são mapeados para LISTENING, TRANSCRIBING, THINKING, TOOL_EXECUTION, SPEAKING, IDLE e ERROR. O heartbeat usa ping/pong e o supervisor reconecta com backoff quando a sessão termina.

Compatibilidade: se um backend antigo não responder hello_ack, a conexão pode continuar após o CONNECTED inicial.

## Deduplicação e isolamento

A resposta pode aparecer no retorno HTTP e no EventBus via WebSocket. A deduplicação usa turn_id e texto normalizado para entregar uma única resposta. Em reconnect, o session_id muda e respostas stale permanecem descartadas.

## Voice Processor Bridge

O bridge atual expõe health e capabilities para o componente VoiceProcessorBridge da NYRA. Ele não transporta transcript. O bind padrão é local; allow_lan precisa ser habilitado explicitamente.

fallback_internal informa que a NYRA deve continuar com seu processamento interno quando o Satellite estiver offline.

## Inicialização da NYRA

Inicie a aplicação principal conforme a documentação dela e confirme:

    GET http://127.0.0.1:8000/api/health

Depois inicie o Satellite. Paths da instalação da NYRA são locais ao operador e não são parte deste repositório.
