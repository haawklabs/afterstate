# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Installed Docker controls for overlapping admission and isolated quarantine."""

import argparse
import asyncio
import os
import runpy
from functools import partial
from pathlib import Path

from afterstate._admission import Gate
from afterstate.live import snapshot
from afterstate.recovery import recover, verify

HERE = Path(__file__).resolve().parent


def workload(framework, scored):
    if framework == "harbor":
        from harbor.models.trial.config import AgentConfig, TaskConfig, TrialConfig

        task = HERE / "harbor-example" / "task"
        example = runpy.run_path(str(task.parent / "local_trials.py"))

        async def check(result):
            assert len(result.trials) == 2
            assert all(t.verifier_result.rewards == {"reward": 1.0} for t in result.trials)
            scored.touch()

        return dict(
            image=example["IMAGE"],
            configs=[
                TrialConfig(
                    task=TaskConfig(path=task),
                    trial_name=f"orders-{n}",
                    agent=AgentConfig(name="oracle"),
                )
                for n in range(2)
            ],
            on_result=check,
        )

    from afterstate.inspect import OwnedDocker
    from inspect_ai import Task
    from inspect_ai.dataset import Sample

    example = runpy.run_path(str(HERE / "local_task.py"))

    async def check(result):
        samples = sorted(result.logs[0].samples, key=lambda sample: sample.id)
        assert [sample.scores["correct_answer"].value for sample in samples] == [7, 0]
        scored.touch()

    return dict(
        task=Task(
            name="parallel",
            dataset=[Sample(id=1, input="5", target="10"), Sample(id=2, input="8", target="0")],
            solver=example["double_integer"](),
            scorer=example["correct_answer"](),
        ),
        binary=HERE / "afterstate",
        contract={
            "version": "afterstate/v1",
            "operation": "resume",
            "rules": [{"probe": "tmp_visible", "expectation": "retain"}],
        },
        docker=OwnedDocker(image=example["IMAGE"]),
        model="mockllm/model",
        on_result=check,
    )


def factory(framework, root, fault, worker):
    activate = Gate.activate

    async def overlap(self, permit, generation):
        await activate(self, permit, generation)
        (root / f"active-{worker}-{permit.ordinal}").touch()
        if permit.ordinal == 1:
            async with asyncio.timeout(60):
                while not (root / f"active-{1 - worker}-1").exists():
                    await asyncio.sleep(0.05)
            if fault == "crash" and worker == 0:
                os._exit(17)

    Gate.activate = overlap
    if fault == "unknown" and worker == 0:
        original = Gate.verify

        async def uncertain(self, operation):
            async def unavailable():
                await operation()
                return None

            return await original(self, unavailable)

        Gate.verify = uncertain
    return workload(framework, root / f"scored-{worker}")


async def main(framework, root, fault):
    if framework == "inspect":
        from afterstate.inspect import evaluate_parallel_async
    else:
        from afterstate.harbor import evaluate_parallel_async

    result = await evaluate_parallel_async(
        partial(factory, framework, root, fault), workers=2, work_dir=root, timeout=300
    )
    assert result.complete == (fault == "clean")
    for worker, item in enumerate(result.workers):
        directory = root / f"worker-{worker:02d}"
        held = worker == 0 and fault != "clean"
        assert item.worker == worker and (root / f"active-{worker}-1").exists()
        assert (root / f"active-{worker}-2").exists() != held
        if held:
            assert item.phase == "quarantined" and item.verified is None
            if fault == "unknown":
                assert snapshot(directory)["phase"] == "quarantined"
        else:
            assert item.phase == "closed" and item.verified == 2
            assert (root / f"scored-{worker}").exists()
            assert snapshot(directory)["counts"] == {"verified": 2, "failed": 0, "unknown": 0}
        if held and fault == "crash":
            assert (await verify(directory))["decision"] == "failed"
            await recover(directory)
        assert (await verify(directory))["decision"] == "verified"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("framework", choices=("inspect", "harbor"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--fault", choices=("unknown", "clean", "crash"), default="unknown")
    args = parser.parse_args()
    args.root.mkdir(mode=0o700)
    run = args.root / "run"
    try:
        asyncio.run(main(args.framework, run, args.fault))
    finally:
        if args.fault == "crash" and (run / "worker-00").exists():
            asyncio.run(recover(run / "worker-00"))
