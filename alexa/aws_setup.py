#!/usr/bin/env python3
"""Sets up the Amazon (AWS) side of Alexa for the lights. Run in AWS CloudShell:

  python3 aws_setup.py amzn1.ask.skill.YOUR-SKILL-ID

Safe to run again: it brings everything up to date. Nothing secret is in here.
(This is a template: tools/alexa_setup.py fills in the two values below.)
"""
import io
import json
import sys
import time
import zipfile

import boto3

CSR = """@CSR@"""
CODE = @CODE@
REGION = "eu-west-1"            # Ireland: the one Alexa uses for UK English
NAME = "xmas-lights"


def main(skill):
    if not skill.startswith("amzn1.ask.skill."):
        sys.exit("The skill ID starts with amzn1.ask.skill.")
    aws = boto3.session.Session(region_name=REGION)
    account = aws.client("sts").get_caller_identity()["Account"]
    iot, iam, lam, logs = (aws.client(x) for x in ("iot", "iam", "lambda", "logs"))

    def arn(kind, name):
        return "arn:aws:iot:%s:%s:%s/%s" % (REGION, account, kind, name)

    def allow(*rules):
        return json.dumps({"Version": "2012-10-17", "Statement": [
            {"Effect": "Allow", "Action": a, "Resource": r} for a, r in rules]})

    # What the boards may do: only these topics, only these names.
    rules = allow(
        ("iot:Connect", arn("client", "xmas-plasma-*")),
        (["iot:Publish", "iot:RetainPublish"], [arn("topic", "xmas/state"), arn("topic", "xmas/online/*")]),
        ("iot:Subscribe", arn("topicfilter", "xmas/do")),
        ("iot:Receive", arn("topic", "xmas/do")))
    try:
        iot.create_policy(policyName=NAME, policyDocument=rules)
    except iot.exceptions.ResourceAlreadyExistsException:
        for v in iot.list_policy_versions(policyName=NAME)["policyVersions"]:
            if not v["isDefaultVersion"]:
                iot.delete_policy_version(policyName=NAME, policyVersionId=v["versionId"])
        iot.create_policy_version(policyName=NAME, policyDocument=rules, setAsDefault=True)
    cert = iot.create_certificate_from_csr(certificateSigningRequest=CSR, setAsActive=True)
    iot.attach_policy(policyName=NAME, target=cert["certificateArn"])
    host = iot.describe_endpoint(endpointType="iot:Data-ATS")["endpointAddress"]
    print("1 of 3: link for the lights is ready")

    # What the skill's code may do.
    role = NAME + "-skill"
    try:
        iam.create_role(RoleName=role, AssumeRolePolicyDocument=json.dumps({
            "Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole",
                                                    "Principal": {"Service": "lambda.amazonaws.com"}}]}))
    except iam.exceptions.EntityAlreadyExistsException:
        pass
    iam.attach_role_policy(RoleName=role,
                           PolicyArn="arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole")
    iam.put_role_policy(RoleName=role, PolicyName=NAME, PolicyDocument=allow(
        ("iot:Publish", arn("topic", "xmas/do")),
        ("iot:GetRetainedMessage", arn("topic", "xmas/*"))))

    box = io.BytesIO()
    with zipfile.ZipFile(box, "w") as z:
        info = zipfile.ZipInfo("lambda_function.py", (2026, 1, 1, 0, 0, 0))
        info.external_attr = 0o644 << 16
        z.writestr(info, CODE)
    try:
        lam.get_function(FunctionName=NAME)
        lam.update_function_code(FunctionName=NAME, ZipFile=box.getvalue())
    except lam.exceptions.ResourceNotFoundException:
        for left in range(15, -1, -1):
            try:
                lam.create_function(
                    FunctionName=NAME, Runtime="python3.13", Handler="lambda_function.lambda_handler",
                    Role="arn:aws:iam::%s:role/%s" % (account, role), Code={"ZipFile": box.getvalue()},
                    Timeout=7, MemorySize=256)
                break
            except lam.exceptions.InvalidParameterValueException:
                if not left:
                    raise
                time.sleep(3)           # a new role takes a few seconds to work
    try:                                # only this skill may use it
        lam.remove_permission(FunctionName=NAME, StatementId="alexa")
    except lam.exceptions.ResourceNotFoundException:
        pass
    lam.add_permission(FunctionName=NAME, StatementId="alexa", Action="lambda:InvokeFunction",
                       Principal="alexa-connectedhome.amazon.com", EventSourceToken=skill)
    group = "/aws/lambda/" + NAME
    try:
        logs.create_log_group(logGroupName=group)
    except logs.exceptions.ResourceAlreadyExistsException:
        pass
    logs.put_retention_policy(logGroupName=group, retentionInDays=7)
    print("2 of 3: the skill's code is ready")

    with open("lights-alexa.json", "w") as f:
        json.dump({"host": host, "certificate": cert["certificatePem"]}, f)
    print("3 of 3: wrote lights-alexa.json, for the Pi")
    print("\nPaste this into the skill, as the default endpoint and for Europe:\n\n  "
          "arn:aws:lambda:%s:%s:function:%s\n" % (REGION, account, NAME))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1].strip())
