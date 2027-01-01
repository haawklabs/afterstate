# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Two fixed shards using the local Docker examples and no remote model calls."""

import argparse
import asyncio
import json
from dataclasses import asdict
from functools import partial
from pathlib import Path

IMAGE = "python@sha256:d1f53c761efb83cc3c238a8ee02e85384c7482f2b282fcbc817e5a38e3d55cd7"


def inspect_shard(binary, worker):
    from afterstate.inspect import OwnedDocker
    from inspect_ai import Task
    from inspect_ai.dataset import Sample
    from inspect_ai.model import ModelOutput
    from inspect_ai.scorer import match
    from inspect_ai.solver import solver
    from inspect_ai.util import sandbox

    @solver
    def echo_number():
        async def solve(state, generate):
            result = await sandbox().exec(["echo", state.input], timeout=15, timeout_retry=False)
            if result.returncode:
                raise RuntimeError("local computation failed")
            state.output = ModelOutput.from_content("mockllm/model", result.stdout.strip())
            return state

        return solve

    samples = [
        Sample(id=i, input=str(i), target=str(i)) for i in range(2 * worker + 1, 2 * worker + 3)
    ]
    return dict(
        task=Task(dataset=samples, solver=echo_number(), scorer=match()),
        binary=binary,
        docker=OwnedDocker(image=IMAGE),
        model="mockllm/model",
        contract={
            "version": "afterstate/v1",
            "operation": "resume",
            "rules": [{"probe": "tmp_visible", "expectation": "retain"}],
        },
    )


def harbor_shard(worker):
    from harbor.models.trial.config import AgentConfig, TaskConfig, TrialConfig

    task = Path(__file__).resolve().parents[1] / "harbor" / "task"
    configs = [
        TrialConfig(
            task=TaskConfig(path=task),
            trial_name=f"orders-{worker}-{index}",
            agent=AgentConfig(name="oracle"),
        )
        for index in (1, 2)
    ]
    return dict(configs=configs, image=IMAGE)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("framework", choices=["inspect", "harbor"])
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--binary", type=Path)
    args = parser.parse_args()
    if args.framework == "inspect":
        from afterstate.inspect import evaluate_parallel_async

        if not args.binary:
            parser.error("Inspect requires --binary")
        factory = partial(inspect_shard, args.binary.resolve())
    else:
        from afterstate.harbor import evaluate_parallel_async

        if not (Path(__file__).resolve().parents[1] / "harbor/task/task.toml").is_file():
            parser.error("keep the example next to the bundled examples/harbor/task directory")
        factory = harbor_shard

    result = await evaluate_parallel_async(factory, workers=2, work_dir=args.work_dir)
    print(json.dumps(asdict(result)))
    return 0 if result.complete else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
