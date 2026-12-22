"""
AWS connector — CloudWatch, EKS, and S3.

Ingests infrastructure knowledge for engineering use cases:
- CloudWatch: alarms, alarm history, dashboard configs
- EKS: cluster info, services, deployments, namespaces
- S3: documents/runbooks from specified buckets

Auth: AWS access key + secret key (or uses default credential chain).
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncGenerator, Dict, List, Optional

from connectors.base import BaseConnector, ConnectorDocument
from connectors.errors import (
    ConnectorError,
    CredentialExpiredError,
    CredentialMissingError,
    InsufficientPermissionsError,
)

logger = logging.getLogger(__name__)

TEXT_EXTENSIONS = {".md", ".txt", ".yaml", ".yml", ".json", ".toml", ".ini", ".cfg", ".conf", ".sh", ".py", ".tf", ".hcl"}
MAX_S3_FILE_SIZE = 100_000


def _boto_session(config: Dict[str, Any]):
    import boto3

    kwargs: Dict[str, Any] = {}
    if config.get("aws_access_key_id"):
        kwargs["aws_access_key_id"] = config["aws_access_key_id"]
        kwargs["aws_secret_access_key"] = config.get("aws_secret_access_key", "")
    if config.get("region"):
        kwargs["region_name"] = config["region"]
    return boto3.Session(**kwargs)


class AWSConnector(BaseConnector):
    source_type = "aws"

    async def validate_credentials(self, config: Dict[str, Any]) -> None:
        region = config.get("region", "")
        if not region:
            raise CredentialMissingError("AWS region is required", "aws")

        def _validate():
            session = _boto_session(config)
            sts = session.client("sts")
            try:
                identity = sts.get_caller_identity()
                return identity.get("Account", "")
            except Exception as e:
                err = str(e).lower()
                if "invalid" in err or "expired" in err:
                    raise CredentialExpiredError("AWS credentials invalid or expired", "aws")
                if "denied" in err or "unauthorized" in err:
                    raise InsufficientPermissionsError("AWS credentials lack permissions", "aws")
                raise ConnectorError(f"AWS validation failed: {e}", "aws")

        account = await asyncio.to_thread(_validate)
        logger.info(f"aws_validated account={account}")

    async def fetch_all(self, config: Dict[str, Any]) -> AsyncGenerator[ConnectorDocument, None]:
        async for doc in self._fetch_data(config, last_synced=None):
            yield doc

    async def fetch_since(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
        cursor: Dict[str, Any],
    ) -> tuple[AsyncGenerator[ConnectorDocument, None], Dict[str, Any]]:
        async def _gen() -> AsyncGenerator[ConnectorDocument, None]:
            async for doc in self._fetch_data(config, last_synced):
                yield doc

        return _gen(), dict(cursor)

    async def _fetch_data(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
    ) -> AsyncGenerator[ConnectorDocument, None]:
        sources = config.get("sources", ["cloudwatch", "eks"])

        if "cloudwatch" in sources:
            async for doc in self._fetch_cloudwatch(config, last_synced):
                yield doc

        if "eks" in sources:
            cluster_name = config.get("eks_cluster", "")
            if cluster_name:
                async for doc in self._fetch_eks(config, cluster_name):
                    yield doc

        if "s3" in sources:
            bucket = config.get("s3_bucket", "")
            prefix = config.get("s3_prefix", "")
            if bucket:
                async for doc in self._fetch_s3(config, bucket, prefix, last_synced):
                    yield doc

    async def _fetch_cloudwatch(
        self, config: Dict[str, Any], last_synced: Optional[datetime]
    ) -> AsyncGenerator[ConnectorDocument, None]:
        def _get_alarms():
            session = _boto_session(config)
            cw = session.client("cloudwatch")
            alarms = []
            paginator = cw.get_paginator("describe_alarms")
            for page in paginator.paginate():
                for alarm in page.get("MetricAlarms", []):
                    alarms.append(alarm)
                for alarm in page.get("CompositeAlarms", []):
                    alarms.append(alarm)
            return alarms

        alarms = await asyncio.to_thread(_get_alarms)

        for alarm in alarms:
            name = alarm.get("AlarmName", "")
            description = alarm.get("AlarmDescription", "") or ""
            state = alarm.get("StateValue", "")
            metric = alarm.get("MetricName", "")
            namespace = alarm.get("Namespace", "")
            threshold = alarm.get("Threshold", "")
            comparison = alarm.get("ComparisonOperator", "")
            period = alarm.get("Period", "")
            actions = alarm.get("AlarmActions", [])
            updated = alarm.get("StateUpdatedTimestamp")

            if last_synced and updated and updated.replace(tzinfo=timezone.utc) <= last_synced:
                continue

            content = (
                f"Alarm: {name}\n"
                f"State: {state}\n"
                f"Metric: {namespace}/{metric}\n"
                f"Condition: {comparison} {threshold} (period: {period}s)\n"
                f"Description: {description}\n"
                f"Actions: {', '.join(actions) if actions else 'None'}"
            )

            yield ConnectorDocument(
                content=content,
                title=f"CloudWatch Alarm: {name}",
                source_type="aws",
                source_url=f"https://{config.get('region', 'us-east-1')}.console.aws.amazon.com/cloudwatch/home#alarmsV2:alarm/{name}",
                source_id=f"cw:alarm:{name}",
                updated_at=updated.replace(tzinfo=timezone.utc) if updated else None,
                metadata={"aws_service": "cloudwatch", "alarm_state": state},
            )

        def _get_alarm_history():
            session = _boto_session(config)
            cw = session.client("cloudwatch")
            start = last_synced or (datetime.now(timezone.utc) - timedelta(days=7))
            history = cw.describe_alarm_history(
                StartDate=start,
                EndDate=datetime.now(timezone.utc),
                HistoryItemType="StateUpdate",
                MaxRecords=50,
            )
            return history.get("AlarmHistoryItems", [])

        history_items = await asyncio.to_thread(_get_alarm_history)

        for item in history_items:
            alarm_name = item.get("AlarmName", "")
            timestamp = item.get("Timestamp")
            summary = item.get("HistorySummary", "")
            data = item.get("HistoryData", "")

            content = (
                f"Alarm State Change: {alarm_name}\n"
                f"Time: {timestamp}\n"
                f"Summary: {summary}\n"
            )
            if data:
                try:
                    parsed = json.loads(data)
                    old_state = parsed.get("oldState", {}).get("stateValue", "")
                    new_state = parsed.get("newState", {}).get("stateValue", "")
                    reason = parsed.get("newState", {}).get("stateReason", "")
                    content += f"Transition: {old_state} → {new_state}\nReason: {reason}"
                except (json.JSONDecodeError, KeyError):
                    pass

            yield ConnectorDocument(
                content=content,
                title=f"Alarm Event: {alarm_name} at {timestamp}",
                source_type="aws",
                source_id=f"cw:history:{alarm_name}:{timestamp}",
                updated_at=timestamp.replace(tzinfo=timezone.utc) if timestamp else None,
                metadata={"aws_service": "cloudwatch", "event_type": "alarm_state_change"},
            )

    async def _fetch_eks(
        self, config: Dict[str, Any], cluster_name: str
    ) -> AsyncGenerator[ConnectorDocument, None]:
        def _get_cluster_info():
            session = _boto_session(config)
            eks = session.client("eks")
            cluster = eks.describe_cluster(name=cluster_name)["cluster"]
            return cluster

        def _get_k8s_resources():
            import subprocess
            results = {}
            for resource in ["deployments", "services", "namespaces"]:
                try:
                    out = subprocess.run(
                        ["kubectl", "get", resource, "-A", "-o", "json",
                         "--context", f"arn:aws:eks:{config.get('region', 'us-west-2')}:{config.get('account', '')}:cluster/{cluster_name}"],
                        capture_output=True, text=True, timeout=30
                    )
                    if out.returncode == 0:
                        results[resource] = json.loads(out.stdout)
                except Exception as e:
                    logger.warning(f"kubectl_failed resource={resource}: {e}")
            return results

        try:
            cluster = await asyncio.to_thread(_get_cluster_info)
        except Exception as e:
            logger.warning(f"eks_describe_failed: {e}")
            return

        version = cluster.get("version", "")
        status = cluster.get("status", "")
        endpoint = cluster.get("endpoint", "")
        platform_version = cluster.get("platformVersion", "")
        created = cluster.get("createdAt")

        content = (
            f"EKS Cluster: {cluster_name}\n"
            f"Version: {version} (Platform: {platform_version})\n"
            f"Status: {status}\n"
            f"Endpoint: {endpoint}\n"
            f"Region: {config.get('region', '')}\n"
        )

        tags = cluster.get("tags", {})
        if tags:
            content += f"Tags: {json.dumps(tags)}\n"

        yield ConnectorDocument(
            content=content,
            title=f"EKS Cluster: {cluster_name}",
            source_type="aws",
            source_url=f"https://{config.get('region', 'us-west-2')}.console.aws.amazon.com/eks/home#/clusters/{cluster_name}",
            source_id=f"eks:cluster:{cluster_name}",
            updated_at=created.replace(tzinfo=timezone.utc) if created else None,
            metadata={"aws_service": "eks", "k8s_version": version},
        )

        try:
            k8s = await asyncio.to_thread(_get_k8s_resources)
        except Exception as e:
            logger.warning(f"kubectl_resources_failed: {e}")
            return

        for resource_type, data in k8s.items():
            items = data.get("items", [])
            for item in items:
                meta = item.get("metadata", {})
                name = meta.get("name", "")
                namespace = meta.get("namespace", "")
                spec = item.get("spec", {})

                if resource_type == "deployments":
                    replicas = spec.get("replicas", 0)
                    containers = [c.get("name", "") for c in spec.get("template", {}).get("spec", {}).get("containers", [])]
                    images = [c.get("image", "") for c in spec.get("template", {}).get("spec", {}).get("containers", [])]
                    content = (
                        f"Deployment: {namespace}/{name}\n"
                        f"Replicas: {replicas}\n"
                        f"Containers: {', '.join(containers)}\n"
                        f"Images: {', '.join(images)}"
                    )
                elif resource_type == "services":
                    svc_type = spec.get("type", "")
                    ports = [f"{p.get('port')}/{p.get('protocol', 'TCP')}" for p in spec.get("ports", [])]
                    content = (
                        f"Service: {namespace}/{name}\n"
                        f"Type: {svc_type}\n"
                        f"Ports: {', '.join(ports)}"
                    )
                elif resource_type == "namespaces":
                    content = f"Namespace: {name}\nStatus: {item.get('status', {}).get('phase', '')}"
                else:
                    continue

                yield ConnectorDocument(
                    content=content,
                    title=f"{resource_type.rstrip('s').title()}: {namespace}/{name}" if namespace else f"{resource_type.rstrip('s').title()}: {name}",
                    source_type="aws",
                    source_id=f"eks:{resource_type}:{namespace}:{name}",
                    metadata={"aws_service": "eks", "resource_type": resource_type},
                )

    async def _fetch_s3(
        self,
        config: Dict[str, Any],
        bucket: str,
        prefix: str,
        last_synced: Optional[datetime],
    ) -> AsyncGenerator[ConnectorDocument, None]:
        def _list_and_fetch():
            session = _boto_session(config)
            s3 = session.client("s3")
            docs = []

            paginator = s3.get_paginator("list_objects_v2")
            params: Dict[str, Any] = {"Bucket": bucket}
            if prefix:
                params["Prefix"] = prefix

            for page in paginator.paginate(**params):
                for obj in page.get("Contents", []):
                    key = obj.get("Key", "")
                    modified = obj.get("LastModified")
                    size = obj.get("Size", 0)

                    if size > MAX_S3_FILE_SIZE or size == 0:
                        continue

                    ext = "." + key.rsplit(".", 1)[-1].lower() if "." in key else ""
                    if ext not in TEXT_EXTENSIONS:
                        continue

                    if last_synced and modified and modified.replace(tzinfo=timezone.utc) <= last_synced:
                        continue

                    try:
                        response = s3.get_object(Bucket=bucket, Key=key)
                        content = response["Body"].read().decode("utf-8", errors="replace")
                        docs.append({
                            "key": key,
                            "content": content[:MAX_S3_FILE_SIZE],
                            "modified": modified,
                        })
                    except Exception as e:
                        logger.warning(f"s3_read_failed key={key}: {e}")

            return docs

        documents = await asyncio.to_thread(_list_and_fetch)

        for doc in documents:
            yield ConnectorDocument(
                content=doc["content"],
                title=doc["key"].rsplit("/", 1)[-1],
                source_type="aws",
                source_url=f"https://s3.console.aws.amazon.com/s3/object/{bucket}?prefix={doc['key']}",
                source_id=f"s3:{bucket}:{doc['key']}",
                updated_at=doc["modified"].replace(tzinfo=timezone.utc) if doc["modified"] else None,
                metadata={"aws_service": "s3", "bucket": bucket, "key": doc["key"]},
            )
