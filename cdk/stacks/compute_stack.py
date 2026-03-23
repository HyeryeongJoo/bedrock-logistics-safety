from aws_cdk import CfnOutput, Duration, Stack
import aws_cdk.aws_ec2 as ec2
import aws_cdk.aws_ecs as ecs
import aws_cdk.aws_ecs_patterns as ecs_patterns
import aws_cdk.aws_iam as iam
import aws_cdk.aws_s3 as s3
import aws_cdk.aws_dynamodb as dynamodb
from constructs import Construct


class ComputeStack(Stack):
    def __init__(
        self,
        scope: Construct,
        id: str,
        vpc: ec2.IVpc,
        bucket: s3.IBucket,
        table: dynamodb.ITable,
        **kwargs,
    ):
        super().__init__(scope, id, **kwargs)

        cluster = ecs.Cluster(self, "Cluster", vpc=vpc)

        task_def = ecs.FargateTaskDefinition(
            self,
            "AppTask",
            cpu=1024,
            memory_limit_mib=4096,
            ephemeral_storage_gib=40,
        )

        task_def.add_container(
            "App",
            image=ecs.ContainerImage.from_asset("../app"),
            logging=ecs.LogDrivers.aws_logs(stream_prefix="logistics-safety"),
            environment={
                "S3_BUCKET": bucket.bucket_name,
                "DYNAMODB_TABLE": table.table_name,
                "AWS_REGION": self.region,
                "AWS_ACCOUNT_ID": self.account,
                "BEDROCK_MODEL_ID": "twelvelabs.pegasus-1-2-v1:0",
            },
            port_mappings=[ecs.PortMapping(container_port=8501)],
        )

        # S3 read/write for video upload
        bucket.grant_read_write(task_def.task_role)

        # DynamoDB read/write for results
        table.grant_read_write_data(task_def.task_role)

        # Bedrock InvokeModel permission
        task_def.task_role.add_to_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=[
                    f"arn:aws:bedrock:{self.region}::foundation-model/twelvelabs.pegasus-1-2-v1:0",
                ],
            )
        )

        service = ecs_patterns.ApplicationLoadBalancedFargateService(
            self,
            "AppService",
            cluster=cluster,
            task_definition=task_def,
            desired_count=1,
            listener_port=80,
            public_load_balancer=True,
            assign_public_ip=False,
            health_check_grace_period=Duration.seconds(60),
            open_listener=False,
        )

        # Restrict ALB SG: allow only CloudFront origin-facing IPs
        alb_sg = service.load_balancer.connections.security_groups[0]
        alb_sg.add_ingress_rule(
            peer=ec2.Peer.prefix_list("pl-3b927c52"),
            connection=ec2.Port.tcp(80),
            description="Allow inbound HTTP from CloudFront only",
        )

        service.target_group.configure_health_check(
            path="/_stcore/health",
            healthy_http_codes="200",
        )

        service.service.auto_scale_task_count(
            min_capacity=1, max_capacity=5
        ).scale_on_cpu_utilization("CpuScaling", target_utilization_percent=70)

        self.alb = service.load_balancer

        CfnOutput(self, "AlbDns", value=service.load_balancer.load_balancer_dns_name)
