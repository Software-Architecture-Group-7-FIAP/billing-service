import json
from typing import Any

import boto3


class Broker:
    """Fila de comandos do servico + topico de eventos com uma fila que o observa (moto)."""

    def __init__(self) -> None:
        self.sqs: Any = boto3.client("sqs", region_name="us-east-1")
        sns = boto3.client("sns", region_name="us-east-1")
        self.commands = self._queue("commands.fifo", VisibilityTimeout="0")
        self.events = self._queue("events-observer.fifo")
        topic = sns.create_topic(Name="events.fifo", Attributes={"FifoTopic": "true"})
        self.topic = topic["TopicArn"]
        arn = self.sqs.get_queue_attributes(QueueUrl=self.events, AttributeNames=["QueueArn"])
        sns.subscribe(
            TopicArn=self.topic,
            Protocol="sqs",
            Endpoint=arn["Attributes"]["QueueArn"],
            Attributes={"RawMessageDelivery": "true"},
        )

    def _queue(self, name: str, **attributes: str) -> str:
        created = self.sqs.create_queue(
            QueueName=name, Attributes={"FifoQueue": "true", **attributes}
        )
        return str(created["QueueUrl"])

    def send(self, body: str) -> None:
        self.sqs.send_message(
            QueueUrl=self.commands,
            MessageBody=body,
            MessageGroupId="7",
            MessageDeduplicationId=str(hash(body)),
        )

    def waiting(self) -> int:
        attributes = self.sqs.get_queue_attributes(
            QueueUrl=self.commands, AttributeNames=["ApproximateNumberOfMessages"]
        )
        return int(attributes["Attributes"]["ApproximateNumberOfMessages"])

    def published(self) -> list[dict]:
        found: list[dict] = []
        while batch := self.sqs.receive_message(QueueUrl=self.events).get("Messages"):
            for raw in batch:
                self.sqs.delete_message(QueueUrl=self.events, ReceiptHandle=raw["ReceiptHandle"])
                found = [*found, json.loads(raw["Body"])]
        return found
