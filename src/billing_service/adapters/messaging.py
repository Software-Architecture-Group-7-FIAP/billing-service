"""SQS (comandos) e SNS (eventos), FIFO por OS. Roda em threads do processo da API."""

import logging
from collections.abc import Callable
from threading import Event
from typing import Any

from billing_service import telemetry
from billing_service.adapters.dynamo.outbox import DynamoOutbox
from billing_service.application.messages import Message

logger = logging.getLogger(__name__)

# boto3 nao tem tipos para os clients; o alias deixa explicito onde eles circulam.
AwsClient = Any

POLL_SECONDS = 20
SWEEP_SECONDS = 30


class SnsPublisher:
    def __init__(self, sns: AwsClient, topic_arn: str) -> None:
        self._sns = sns
        self._topic_arn = topic_arn

    def publish(self, message: Message) -> None:
        self._sns.publish(
            TopicArn=self._topic_arn,
            Message=telemetry.traced(message).model_dump_json(),
            MessageGroupId=message.group,
            MessageDeduplicationId=message.id,
        )


class SqsWorker:
    def __init__(
        self,
        sqs: AwsClient,
        queue_url: str,
        handle: Callable[[Message], Message | None],
        publisher: SnsPublisher,
    ) -> None:
        self._sqs = sqs
        self._queue_url = queue_url
        self._handle = handle
        self._publisher = publisher

    def poll(self, wait_seconds: int = POLL_SECONDS) -> None:
        """Uma mensagem por vez. So apaga depois de publicar a resposta: uma queda no meio repete o
        comando, que e idempotente."""
        response = self._sqs.receive_message(
            QueueUrl=self._queue_url, MaxNumberOfMessages=1, WaitTimeSeconds=wait_seconds
        )
        for raw in response.get("Messages", []):
            command = Message.model_validate_json(raw["Body"])
            with telemetry.consuming(command):
                reply = self._handle(command)
                if reply is not None:
                    self._publisher.publish(reply)
            self._sqs.delete_message(QueueUrl=self._queue_url, ReceiptHandle=raw["ReceiptHandle"])


class OutboxRelay:
    """Publica o outbox quando avisado e, por seguranca, a cada 30 s (cobre queda do pod)."""

    def __init__(self, outbox: DynamoOutbox, publisher: SnsPublisher, signal: Event) -> None:
        self._outbox = outbox
        self._publisher = publisher
        self._signal = signal

    def flush(self) -> None:
        for message in self._outbox.pending():
            self._publisher.publish(message)
            self._outbox.delete(message)

    def wait_and_flush(self) -> None:
        self._signal.wait(SWEEP_SECONDS)
        self._signal.clear()
        self.flush()


def run_forever(name: str, step: Callable[[], None], stop: Event, backoff: float = 5) -> None:
    while not stop.is_set():
        try:
            step()
        except Exception:  # a thread nao pode morrer com o pod saudavel
            logger.exception("Falha em %s; nova tentativa em %ss", name, backoff)
            stop.wait(backoff)
