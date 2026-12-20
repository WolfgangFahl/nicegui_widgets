"""
Created on 2026-12-20

@author: wf
"""

import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import List, Optional

from basemkit.base_cmd import BaseCmd

from ngwidgets.ai_tasks import AITasks
from ngwidgets.version import Version


class AITaskCmd(BaseCmd):
    """
    command line interface for AI tasks
    """

    def __init__(self, version=None, description: Optional[str] = None):
        """
        constructor

        Args:
            version: the version metadata, defaults to the ngwidgets Version
            description(str): optional command line description
        """
        if version is None:
            version = Version()
        if description is None:
            description = "perform a configured AI task"
        super().__init__(version=version, description=description)
        self.ai_tasks: Optional[AITasks] = None

    def add_arguments(self, parser: ArgumentParser):
        """
        add the aitask arguments to the standard arguments

        Args:
            parser(ArgumentParser): the parser to add arguments to
        """
        super().add_arguments(parser)
        parser.add_argument(
            "-c",
            "--config",
            help="ai_tasks YAML file with api, models and tasks [default: ~/.ai_tasks/ai_tasks.yaml if it exists, the ngwidgets example otherwise]",
        )
        parser.add_argument(
            "-l",
            "--list",
            action="store_true",
            help="list the configured tasks and models",
        )
        parser.add_argument("-t", "--task", help="name of the task to perform")
        parser.add_argument("-m", "--model", help="override the model of the task")
        parser.add_argument(
            "-i", "--input", help="text file to be used as input for the task"
        )
        parser.add_argument(
            "-p",
            "--prompt",
            help="prompt or question, asked interactively if omitted",
        )
        parser.add_argument("--image", help="image file or url for vision tasks")
        parser.add_argument(
            "--log",
            action="store_true",
            help="add the prompt to the prompt log, default: log_prompts of the task which is false if not set",
        )
        parser.add_argument(
            "--nolog",
            action="store_true",
            help="do not add the prompt to the prompt log even if log_prompts of the task is true",
        )
        parser.add_argument(
            "--test",
            action="store_true",
            help="check the configuration of the given task or of all tasks: configuration, endpoint, model, round trip with the prompt and limits",
        )

    def get_ai_tasks(self, config: Optional[str] = None) -> AITasks:
        """
        get the AI tasks configuration

        Args:
            config(str): path of the YAML file, the default configuration if None

        Returns:
            AITasks: the configuration
        """
        if self.ai_tasks is None:
            if config:
                self.ai_tasks = AITasks.load_from_yaml_file(config)
            else:
                self.ai_tasks = AITasks.get_instance()
        return self.ai_tasks

    def list_config(self, ai_tasks: AITasks) -> str:
        """
        list the configured tasks and models

        Args:
            ai_tasks(AITasks): the configuration

        Returns:
            str: one line per task and model
        """
        lines: List[str] = ["tasks:"]
        for name, task in ai_tasks.tasks.items():
            description = (task.description or "").strip()
            model = task.model or "-"
            lines.append(f"  {name} ({task.input_type}, model {model}): {description}")
        lines.append("models:")
        for name, model in ai_tasks.models.items():
            input_types = ",".join(model.input_types)
            lines.append(f"  {name}: {model.name} ({input_types})")
        text = "\n".join(lines)
        return text

    def ask_prompt(self) -> Optional[str]:
        """
        ask for the prompt interactively

        Returns:
            str: the prompt or None if there is no terminal or no answer
        """
        prompt = None
        if sys.stdin.isatty():
            answer = input("prompt: ").strip()
            if answer:
                prompt = answer
        return prompt

    def get_task_name(self, ai_tasks: AITasks, args: Namespace) -> Optional[str]:
        """
        get the name of the task to perform: the task given on the
        command line or, if there is a prompt, an input or an image
        to work on, the only task of the configuration

        Args:
            ai_tasks(AITasks): the configuration
            args(Namespace): the command line arguments

        Returns:
            Optional[str]: the task name or None if no task is given
            and the configuration does not have exactly one task
        """
        task_name = args.task
        has_work = bool(args.prompt or args.input or args.image)
        if task_name is None and has_work and len(ai_tasks.tasks) == 1:
            task_name = next(iter(ai_tasks.tasks))
        return task_name

    def get_prompt_text(self, task_prompt: Optional[str], args: Namespace) -> str:
        """
        compose the prompt text from the task prompt, the input file
        and the prompt of the user

        Args:
            task_prompt(Optional[str]): the prompt of the task
            args(Namespace): the command line arguments

        Returns:
            str: the parts separated by an empty line
        """
        parts: List[str] = []
        if task_prompt and task_prompt.strip():
            parts.append(task_prompt.strip())
        if args.input:
            input_text = Path(args.input).read_text(encoding="utf-8")
            parts.append(input_text.strip())
        prompt = args.prompt
        if prompt is None:
            prompt = self.ask_prompt()
        if prompt:
            parts.append(prompt.strip())
        prompt_text = "\n\n".join(parts)
        return prompt_text

    def test_tasks(self, ai_tasks: AITasks, args: Namespace) -> bool:
        """
        check the given task or all tasks and print one line per check

        Args:
            ai_tasks(AITasks): the configuration
            args(Namespace): the command line arguments

        Returns:
            bool: True if all checks passed
        """
        input_text = None
        if args.input:
            input_text = Path(args.input).read_text(encoding="utf-8")
        task_names = [args.task] if args.task else list(ai_tasks.tasks.keys())
        all_ok = True
        for task_name in task_names:
            print(f"{task_name}:")
            checks = ai_tasks.check_task(
                task_name=task_name,
                model_name=args.model,
                prompt=args.prompt,
                input_text=input_text,
            )
            for check in checks:
                print(f"  {check}")
                all_ok = all_ok and check.ok
        return all_ok

    def handle_args(self, args: Namespace) -> bool:
        """
        handle the command line arguments

        Args:
            args(Namespace): the command line arguments

        Returns:
            bool: True if the arguments have been handled
        """
        handled = super().handle_args(args)
        if handled:
            return True
        ai_tasks = self.get_ai_tasks(args.config)
        if args.list:
            print(self.list_config(ai_tasks))
            handled = True
        elif args.test:
            if not self.test_tasks(ai_tasks, args):
                self.exit_code = 1
            handled = True
        else:
            handled = self.perform_task(ai_tasks, args)
        return handled

    def show_chunk(self, text: str, is_reasoning: bool):
        """
        show partial output immediately, reasoning goes to stderr in grey

        Args:
            text(str): the partial output
            is_reasoning(bool): True if the text is reasoning of the model
        """
        if is_reasoning:
            print(f"\033[90m{text}\033[0m", end="", flush=True, file=sys.stderr)
        else:
            if self.in_reasoning:
                print("\n", flush=True, file=sys.stderr)
            print(text, end="", flush=True)
            self.streamed = True
        self.in_reasoning = is_reasoning

    def perform_task(self, ai_tasks: AITasks, args: Namespace) -> bool:
        """
        perform the task given on the command line or the only
        task of the configuration and print the response

        Args:
            ai_tasks(AITasks): the configuration
            args(Namespace): the command line arguments

        Returns:
            bool: True if a task has been performed
        """
        available = ", ".join(ai_tasks.tasks.keys())
        task_name = self.get_task_name(ai_tasks, args)
        performed = False
        if task_name is None:
            self.parser.print_usage()
            if args.prompt or args.input or args.image:
                print(f"no task given with --task. Available: {available}")
            self.exit_code = 1
        else:
            if task_name not in ai_tasks.tasks:
                raise ValueError(f"Unknown task '{task_name}'. Available: {available}")
            task = ai_tasks.tasks[task_name]
            prompt_text = self.get_prompt_text(task.prompt, args)
            params = {}
            if args.image:
                params["image_path"] = args.image
            log_prompts = None
            if args.log:
                log_prompts = True
            if args.nolog:
                log_prompts = False
            # partial output in a terminal only, the complete response otherwise
            self.streamed = False
            self.in_reasoning = False
            on_chunk = self.show_chunk if sys.stdout.isatty() else None
            response = ai_tasks.perform_task(
                task_name=task_name,
                model_name=args.model,
                prompt_override=prompt_text,
                params=params,
                log_prompts=log_prompts,
                on_chunk=on_chunk,
            )
            # the answer is already shown if it was streamed
            print("" if self.streamed else response)
            performed = True
        return performed


def main(argv=None) -> int:
    """
    entry point of the aitask command line interface

    Args:
        argv(list): optional command line arguments

    Returns:
        int: the exit code
    """
    exit_code = AITaskCmd.main(Version(), argv)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
