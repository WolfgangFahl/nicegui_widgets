"""
Created on 2026-12-20

@author: wf
"""

import contextlib
import io
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import List
from unittest.mock import patch

from ngwidgets.ai_tasks import AITasks
from ngwidgets.aitask_cmd import AITaskCmd
from ngwidgets.basetest import Basetest
from ngwidgets.llm import LLM

AI_TASKS_YAML = """api:
    base_url: http://localhost:1/v1
models:
    echo:
        name: test/echo
        provider: test
        input_types:
            - text
tasks:
    summarize:
        description: summarize a document
        prompt: Summarize the document.
        model: echo
        input_type: text
"""


class EchoLLM:
    """
    LLM replacement that needs no provider and returns what it was asked
    """

    def __init__(self):
        self.prompts: List[str] = []

    def ask(
        self,
        prompt_text: str,
        model: str = None,
        temperature: float = 0.7,
        system: str = None,
        log_prompt: bool = True,
    ) -> str:
        self.prompts.append(prompt_text)
        return f"echo: {prompt_text}"


class FakeOpenAI:
    """
    OpenAI client replacement that needs no endpoint and records its requests
    """

    instances: List["FakeOpenAI"] = []

    def __init__(self, api_key: str = None, base_url: str = None):
        self.api_key = api_key
        self.base_url = base_url
        self.requests: List[dict] = []
        completions = SimpleNamespace(create=self.create)
        self.chat = SimpleNamespace(completions=completions)
        self.models = SimpleNamespace(list=self.list_models)
        FakeOpenAI.instances.append(self)

    def list_models(self) -> List[SimpleNamespace]:
        """
        list the models of the endpoint
        """
        if "unreachable" in self.base_url:
            raise ConnectionError("Connection error.")
        models = [SimpleNamespace(id="test/echo")]
        return models

    def stream(self, model: str):
        """
        answer in chunks: reasoning, two parts of the answer and the usage
        """
        for delta in [
            SimpleNamespace(content="", reasoning="hm"),
            SimpleNamespace(content="4"),
            SimpleNamespace(content="2"),
        ]:
            choices = [SimpleNamespace(delta=delta)]
            yield SimpleNamespace(choices=choices, usage=None, model=model)
        usage = SimpleNamespace(total_tokens=9)
        yield SimpleNamespace(choices=[], usage=usage, model=model)

    def create(self, **kwargs) -> SimpleNamespace:
        """
        record the request and answer it
        """
        self.requests.append(kwargs)
        if kwargs.get("stream"):
            return self.stream(kwargs.get("model"))
        message = SimpleNamespace(content="6")
        chat_completion = SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
            usage=SimpleNamespace(total_tokens=7),
            model=kwargs.get("model"),
        )
        return chat_completion


class TestAITaskCmd(Basetest):
    """
    test the aitask command line interface
    """

    def setUp(self, debug=False, profile=True):
        Basetest.setUp(self, debug=debug, profile=profile)
        self.temp_dir = Path(tempfile.mkdtemp())
        self.config = self.temp_dir / "ai_tasks.yaml"
        self.config.write_text(AI_TASKS_YAML, encoding="utf-8")
        self.doc = self.temp_dir / "doc.txt"
        self.doc.write_text("The quick brown fox.\n", encoding="utf-8")

    def run_cmd(self, argv: List[str], echo_llm: EchoLLM = None):
        """
        run the command line interface with the given arguments

        Args:
            argv(list): the command line arguments
            echo_llm(EchoLLM): optional replacement for the LLM of the echo model

        Returns:
            tuple: exit code and captured standard output
        """
        cmd = AITaskCmd()
        if echo_llm:
            ai_tasks = cmd.get_ai_tasks(str(self.config))
            ai_tasks._llms["echo-text"] = echo_llm
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exit_code = cmd.run(argv)
        output = stdout.getvalue()
        if self.debug:
            print(output)
        return exit_code, output

    def test_list(self):
        """
        test listing the tasks and models
        """
        exit_code, output = self.run_cmd(["--config", str(self.config), "--list"])
        self.assertEqual(0, exit_code)
        self.assertIn("summarize (text, model echo): summarize a document", output)
        self.assertIn("echo: test/echo (text)", output)

    def test_task(self):
        """
        test the acceptance criterion of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/104
        """
        echo_llm = EchoLLM()
        argv = [
            "--config",
            str(self.config),
            "--task",
            "summarize",
            "--input",
            str(self.doc),
            "--prompt",
            "Which animal?",
        ]
        exit_code, output = self.run_cmd(argv, echo_llm)
        self.assertEqual(0, exit_code)
        expected = "Summarize the document.\n\nThe quick brown fox.\n\nWhich animal?"
        self.assertEqual([expected], echo_llm.prompts)
        self.assertEqual(f"echo: {expected}\n", output)

    def test_streaming(self):
        """
        test that partial output is delivered while the model answers
        """
        chunks = []
        with patch("ngwidgets.llm.OpenAI", FakeOpenAI):
            llm = LLM(
                api_key="none", base_url="http://localhost:1/v1", model="test/echo"
            )
            prompt = llm.ask_prompt(
                "6*7?", log_prompt=False, on_chunk=lambda *chunk: chunks.append(chunk)
            )
        self.assertEqual([("hm", True), ("4", False), ("2", False)], chunks)
        self.assertEqual("42", prompt.response)
        self.assertEqual(9, prompt.tokens)

    def test_unknown_task(self):
        """
        test that an unknown task ends with exit code 2
        """
        argv = ["--config", str(self.config), "--task", "unknown", "--prompt", "x"]
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            exit_code, _output = self.run_cmd(argv)
        self.assertEqual(2, exit_code)
        self.assertIn("Unknown task 'unknown'", stderr.getvalue())

    def test_no_task(self):
        """
        test that the usage is shown if there is nothing to do
        """
        exit_code, output = self.run_cmd(["--config", str(self.config)])
        self.assertEqual(1, exit_code)
        self.assertIn("usage:", output)

    def test_single_task(self):
        """
        test that the only task of the configuration is performed
        if no task is given, also with an empty task prompt, and that
        the tasks are named if there is more than one of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/104
        """
        yaml_text = AI_TASKS_YAML.replace("prompt: Summarize the document.", "prompt:")
        self.config.write_text(yaml_text, encoding="utf-8")
        echo_llm = EchoLLM()
        argv = ["--config", str(self.config), "--input", str(self.doc)]
        argv.extend(["--prompt", "Which animal?"])
        exit_code, output = self.run_cmd(argv, echo_llm)
        self.assertEqual(0, exit_code)
        expected = "The quick brown fox.\n\nWhich animal?"
        self.assertEqual([expected], echo_llm.prompts)
        self.assertEqual(f"echo: {expected}\n", output)
        # with two tasks the task has to be given
        second_task = """    translate:
        prompt: Translate the document.
        model: echo
"""
        self.config.write_text(AI_TASKS_YAML + second_task, encoding="utf-8")
        exit_code, output = self.run_cmd(argv)
        self.assertEqual(1, exit_code)
        self.assertIn("usage:", output)
        self.assertIn("no task given with --task", output)
        self.assertIn("summarize, translate", output)

    def test_config_dir(self):
        """
        test the ~/.ai_tasks directory of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/105
        """
        self.assertEqual(Path.home() / ".ai_tasks", LLM.get_config_dir())
        config_dir = self.temp_dir / ".ai_tasks"
        with patch.object(LLM, "get_config_dir", return_value=config_dir):
            # without a configuration in ~/.ai_tasks the example is the default
            example_path = AITasks.get_default_yaml_path()
            self.assertEqual(AITasks.get_example_yaml_path(), example_path)
            # the prompt log is in ~/.ai_tasks which is created on demand
            llm = LLM(api_key="no-key-needed", base_url="http://localhost:1/v1")
            self.assertEqual(config_dir, llm.prompts_filepath.parent)
            self.assertTrue(llm.prompts_filepath.name.startswith("prompts_"))
            self.assertTrue(config_dir.is_dir())
            # a configuration in ~/.ai_tasks is the default
            yaml_path = config_dir / "ai_tasks.yaml"
            yaml_path.write_text(AI_TASKS_YAML, encoding="utf-8")
            self.assertEqual(yaml_path, AITasks.get_default_yaml_path())
            ai_tasks = AITasks.load_from_yaml_file(str(yaml_path))
            self.assertIn("summarize", ai_tasks.tasks)

    def test_key_not_required(self):
        """
        test an endpoint without API key of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/109
        """
        base_url = "base_url: http://localhost:1/v1"
        yaml_text = AI_TASKS_YAML.replace(
            base_url, f"{base_url}\n    key_required: false"
        )
        self.config.write_text(yaml_text, encoding="utf-8")
        # neither a key in the environment nor in the key files
        home = self.temp_dir / "home"
        home.mkdir()
        key_names = ["OPENAI_API_KEY", "OPENROUTER_API_KEY"]
        env = {k: v for k, v in os.environ.items() if k not in key_names}
        argv = ["--config", str(self.config), "--task", "summarize", "--prompt", "2*3"]
        argv.append("--log")
        FakeOpenAI.instances = []
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(Path, "home", return_value=home),
            patch("ngwidgets.llm.OpenAI", FakeOpenAI),
        ):
            # an endpoint that requires a key has no client without one
            llm = LLM(base_url="http://localhost:1/v1")
            self.assertFalse(llm.available())
            self.assertEqual(0, len(FakeOpenAI.instances))
            exit_code, output = self.run_cmd(argv)
        self.assertEqual(0, exit_code)
        self.assertEqual("6\n", output)
        self.assertEqual(1, len(FakeOpenAI.instances))
        client = FakeOpenAI.instances[0]
        self.assertEqual(LLM.NO_KEY, client.api_key)
        self.assertEqual(1, len(client.requests))
        prompt_logs = list((home / ".ai_tasks").glob("prompts_*.yaml"))
        self.assertEqual(1, len(prompt_logs))

    def test_context_length(self):
        """
        test the size limit from the context length of the model of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/106
        """
        base_url = "base_url: http://localhost:1/v1"
        keyless_yaml = AI_TASKS_YAML.replace(
            base_url, f"{base_url}\n    key_required: false"
        )
        self.config.write_text(keyless_yaml, encoding="utf-8")
        name = "name: test/echo"
        yaml_text = keyless_yaml.replace(name, f"{name}\n        context_length: 8192")
        argv = ["--config", str(self.config), "--task", "summarize"]
        argv.extend(["--prompt", "x" * 20000])
        home = self.temp_dir / "home"
        home.mkdir()
        with (
            patch.object(Path, "home", return_value=home),
            patch("ngwidgets.llm.OpenAI", FakeOpenAI),
        ):
            # the default limit of 4096 tokens for a model that is not
            # in MODEL_SIZE_LIMITS is too small
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                exit_code, _output = self.run_cmd(argv)
            self.assertEqual(2, exit_code)
            self.assertIn("exceeds size limit of 16384", stderr.getvalue())
            # the context length of the model is sufficient
            self.config.write_text(yaml_text, encoding="utf-8")
            exit_code, output = self.run_cmd(argv)
        self.assertEqual(0, exit_code)
        self.assertEqual("6\n", output)

    def test_model_options(self):
        """
        test passing the options of a model to the endpoint of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/107
        """
        base_url = "base_url: http://localhost:1/v1"
        yaml_text = AI_TASKS_YAML.replace(
            base_url, f"{base_url}\n    key_required: false"
        )
        name = "name: test/echo"
        options = "options:\n            reasoning_effort: none"
        yaml_text = yaml_text.replace(name, f"{name}\n        {options}")
        self.config.write_text(yaml_text, encoding="utf-8")
        argv = ["--config", str(self.config), "--task", "summarize", "--prompt", "2*3"]
        home = self.temp_dir / "home"
        home.mkdir()
        FakeOpenAI.instances = []
        with (
            patch.object(Path, "home", return_value=home),
            patch("ngwidgets.llm.OpenAI", FakeOpenAI),
        ):
            exit_code, _output = self.run_cmd(argv)
        self.assertEqual(0, exit_code)
        request = FakeOpenAI.instances[0].requests[0]
        self.assertEqual({"reasoning_effort": "none"}, request["extra_body"])

    def test_system_and_temperature(self):
        """
        test the system message and the temperature of a task of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/110
        """
        base_url = "base_url: http://localhost:1/v1"
        yaml_text = AI_TASKS_YAML.replace(
            base_url, f"{base_url}\n    key_required: false"
        )
        model = "        model: echo"
        system = "        system: Answer with the number only.\n        temperature: 0"
        yaml_text = yaml_text.replace(model, f"{model}\n{system}")
        self.config.write_text(yaml_text, encoding="utf-8")
        argv = ["--config", str(self.config), "--task", "summarize", "--prompt", "2*3"]
        home = self.temp_dir / "home"
        home.mkdir()
        FakeOpenAI.instances = []
        with (
            patch.object(Path, "home", return_value=home),
            patch("ngwidgets.llm.OpenAI", FakeOpenAI),
        ):
            exit_code, _output = self.run_cmd(argv)
        self.assertEqual(0, exit_code)
        request = FakeOpenAI.instances[0].requests[0]
        self.assertEqual(0, request["temperature"])
        expected = [
            {"role": "system", "content": "Answer with the number only."},
            {"role": "user", "content": "Summarize the document.\n\n2*3"},
        ]
        self.assertEqual(expected, request["messages"])

    def test_prompt_logging_off(self):
        """
        test that prompts are logged only on request of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/108
        """
        base_url = "base_url: http://localhost:1/v1"
        keyless_yaml = AI_TASKS_YAML.replace(
            base_url, f"{base_url}\n    key_required: false"
        )
        model = "        model: echo"
        log_yaml = keyless_yaml.replace(model, f"{model}\n        log_prompts: true")
        argv = ["--config", str(self.config), "--task", "summarize", "--prompt", "2*3"]
        home = self.temp_dir / "home"
        home.mkdir()
        with (
            patch.object(Path, "home", return_value=home),
            patch("ngwidgets.llm.OpenAI", FakeOpenAI),
        ):
            # not logged by default
            self.config.write_text(keyless_yaml, encoding="utf-8")
            exit_code, output = self.run_cmd(argv)
            self.assertEqual(0, exit_code)
            self.assertEqual("6\n", output)
            # switched on in the task configuration and off by option
            self.config.write_text(log_yaml, encoding="utf-8")
            exit_code, _output = self.run_cmd(argv + ["--nolog"])
            self.assertEqual(0, exit_code)
            prompt_logs = list((home / ".ai_tasks").glob("prompts_*.yaml"))
            self.assertEqual(0, len(prompt_logs))
            # switched on in the task configuration
            exit_code, _output = self.run_cmd(argv)
            self.assertEqual(0, exit_code)
            prompt_logs = list((home / ".ai_tasks").glob("prompts_*.yaml"))
            self.assertEqual(1, len(prompt_logs))
            prompt_logs[0].unlink()
            # switched on by option
            self.config.write_text(keyless_yaml, encoding="utf-8")
            exit_code, _output = self.run_cmd(argv + ["--log"])
            self.assertEqual(0, exit_code)
            prompt_logs = list((home / ".ai_tasks").glob("prompts_*.yaml"))
            self.assertEqual(1, len(prompt_logs))

    def test_test_mode(self):
        """
        test the test mode of
        https://github.com/WolfgangFahl/nicegui_widgets/issues/111
        """
        base_url = "base_url: http://localhost:1/v1"
        keyless_yaml = AI_TASKS_YAML.replace(
            base_url, f"{base_url}\n    key_required: false"
        )
        self.config.write_text(keyless_yaml, encoding="utf-8")
        argv = ["--config", str(self.config), "--test"]
        home = self.temp_dir / "home"
        home.mkdir()
        with (
            patch.object(Path, "home", return_value=home),
            patch("ngwidgets.llm.OpenAI", FakeOpenAI),
        ):
            # all tasks with the given prompt
            exit_code, output = self.run_cmd(argv + ["--prompt", "2*3"])
            self.assertEqual(0, exit_code)
            self.assertIn("summarize:", output)
            self.assertIn("✅ round trip: 2*3 → 6", output)
            # every check of a task, the document fits
            task_argv = argv + ["--task", "summarize", "--input", str(self.doc)]
            exit_code, output = self.run_cmd(task_argv)
            self.assertEqual(0, exit_code)
            for name in ["configuration", "endpoint", "model", "round trip", "limits"]:
                self.assertIn(f"✅ {name}: ", output)
            self.assertIn("fits", output)
            # unknown model
            exit_code, output = self.run_cmd(argv + ["--model", "unknown"])
            self.assertEqual(1, exit_code)
            self.assertIn("❌ configuration: Unknown model 'unknown'", output)
            # model that the endpoint does not list
            unlisted_yaml = keyless_yaml.replace("test/echo", "test/unlisted")
            self.config.write_text(unlisted_yaml, encoding="utf-8")
            exit_code, output = self.run_cmd(argv)
            self.assertEqual(1, exit_code)
            self.assertIn("❌ model: test/unlisted is not listed", output)
            # unreachable endpoint
            unreachable_yaml = keyless_yaml.replace("localhost:1", "unreachable:1")
            self.config.write_text(unreachable_yaml, encoding="utf-8")
            exit_code, output = self.run_cmd(argv)
            self.assertEqual(1, exit_code)
            self.assertIn("❌ endpoint: Connection error.", output)
