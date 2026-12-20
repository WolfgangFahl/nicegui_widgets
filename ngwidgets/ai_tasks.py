"""
Created on 2025-12-08

@author: wf
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from basemkit.yamlable import lod_storable

from ngwidgets.llm import LLM, VisionLLM


@lod_storable
class APIConfig:
    """API configuration for LLM services"""

    base_url: str = (
        "https://openrouter.ai/api/v1"  # The endpoint URL for the LLM API provider
    )
    key_required: bool = True  # False for an endpoint that needs no API key


@lod_storable
class ModelConfig:
    """Configuration for an LLM model"""

    name: str  # Full OpenRouter model ID (e.g., google/gemini-2.0-flash-001)
    provider: str  # The model provider organization (e.g., google, openai, anthropic)
    description: Optional[str] = (
        None  # A human-readable summary of the model's capabilities
    )
    context_length: Optional[int] = None  # Maximum context window size in tokens
    options: Optional[Dict[str, Any]] = (
        None  # endpoint options sent with the body of every request
    )
    price_per_mtoken: Optional[float] = None  # cost per million tokens in USD
    input_types: List[str] = field(
        default_factory=lambda: ["text"]
    )  # List of supported modalities (e.g., ["text", "vision"])

    @classmethod
    def from_openai_model(cls, model: Any) -> "ModelConfig":
        """
        Create ModelConfig from an OpenAI API model object.

        The price per million tokens is calculated as the average of input and output costs:
        $$ P_{avg} = \frac{P_{prompt} + P_{completion}}{2} \times 1,000,000 $$
        """
        # Extract provider from model ID
        provider = model.id.split("/")[0] if "/" in model.id else "unknown"

        # Calculate price per million tokens (average of prompt + completion)
        price_per_mtoken = None
        pricing = getattr(model, "pricing", None)
        if pricing:
            avg_price = (float(pricing["prompt"]) + float(pricing["completion"])) / 2
            if avg_price > 0:
                price_per_mtoken = avg_price * 1_000_000

        # Determine input types from architecture modalities
        input_types = ["text"]  # Text is universally supported
        arch = getattr(model, "architecture", {})
        modalities = arch.get("input_modalities", [])

        for modality in modalities:
            if modality in ["image", "audio", "video"] and modality not in input_types:
                input_types.append(modality)

        config_instance = cls(
            name=model.id,
            provider=provider,
            context_length=getattr(model, "context_length", None),
            price_per_mtoken=price_per_mtoken,
            input_types=input_types,
        )
        return config_instance


@lod_storable
class TaskConfig:
    """Configuration for an AI task"""

    prompt: Optional[str] = (
        None  # The system or user prompt template to send to the model
    )
    model: Optional[str] = (
        None  # Key reference to a specific entry in the models dictionary
    )
    description: Optional[str] = None  # Description of what this specific task achieves
    input_type: str = "text"  # The required input modality (e.g., 'text', 'vision')
    system: Optional[str] = None  # system message sent before the prompt
    temperature: Optional[float] = None  # sampling temperature of the task
    log_prompts: bool = False  # True to add the prompts to the prompt log


@dataclass
class TaskCheck:
    """
    result of a single check of a task configuration
    """

    name: str  # what has been checked
    ok: bool  # True if the check passed
    message: str  # the finding

    def __str__(self) -> str:
        """
        get the check as a line

        Returns:
            str: the marker, the name and the message
        """
        marker = "✅" if self.ok else "❌"
        text = f"{marker} {self.name}: {self.message}"
        return text


@lod_storable
class AITasks:
    """Complete AI configuration managing APIs, Models, and Tasks"""

    api: APIConfig = field(default_factory=APIConfig)  # General API connection settings
    models: Dict[str, ModelConfig] = field(
        default_factory=dict
    )  # Dictionary of available models, keyed by a short alias
    tasks: Dict[str, TaskConfig] = field(
        default_factory=dict
    )  # Dictionary of defined tasks, keyed by task name
    _instance: Optional["AITasks"] = None  # Singleton instance storage
    TEST_PROMPT = "2*3"  # minimal prompt for the round trip of check_task
    _llms: Dict[str, LLM] = field(
        default_factory=dict
    )  # Runtime cache of instantiated LLM clients

    @classmethod
    def get_example_yaml_path(cls) -> Path:
        """
        get the path of the packaged example configuration

        Returns:
            Path: the ai_tasks.yaml of the ngwidgets examples
        """
        examples_path = Path(__file__).parent.parent / "ngwidgets_examples"
        yaml_path = examples_path / "ai_tasks.yaml"
        return yaml_path

    @classmethod
    def get_default_yaml_path(cls) -> Path:
        """
        get the path of the default configuration

        Returns:
            Path: ~/.ai_tasks/ai_tasks.yaml if it exists,
            the ngwidgets example otherwise
        """
        yaml_path = LLM.get_config_dir() / "ai_tasks.yaml"
        if not yaml_path.is_file():
            yaml_path = cls.get_example_yaml_path()
        return yaml_path

    @classmethod
    def get_instance(cls, yaml_file_path: Optional[str] = None) -> "AITasks":
        """Retrieve or create singleton instance"""
        if cls._instance is None:
            if yaml_file_path is None:
                yaml_file_path = str(cls.get_default_yaml_path())

            # basemkit lod_storable load method
            cls._instance = cls.load_from_yaml_file(yaml_file_path)

        return cls._instance

    def get_task_and_model(
        self, task_name: str, model_name: Optional[str] = None
    ) -> Tuple[TaskConfig, str, ModelConfig]:
        """
        get the configuration of a task and of its model

        Args:
            task_name: Key of the task in configuration.
            model_name: Optional override for the model key.

        Returns:
            Tuple[TaskConfig, str, ModelConfig]: the task, the key of the model
            and the model

        Raises:
            ValueError: if the task or the model is unknown or the model
                does not support the input type of the task
        """
        if task_name not in self.tasks:
            available = ", ".join(self.tasks.keys())
            raise ValueError(f"Unknown task '{task_name}'. Available: {available}")
        task = self.tasks[task_name]
        target_model_name = model_name if model_name is not None else task.model
        if target_model_name is None:
            raise ValueError(f"No model specified for task '{task_name}'")
        if target_model_name not in self.models:
            available = ", ".join(self.models.keys())
            raise ValueError(
                f"Unknown model '{target_model_name}'. Available: {available}"
            )
        model = self.models[target_model_name]
        if task.input_type not in model.input_types:
            supported = ", ".join(model.input_types)
            raise ValueError(
                f"Model '{target_model_name}' does not support input type '{task.input_type}'. "
                f"Supported types: {supported}"
            )
        return task, target_model_name, model

    def get_llm(self, task: TaskConfig, model_key: str, model: ModelConfig) -> LLM:
        """
        get the cached LLM for the given task and model

        Args:
            task: the task configuration
            model_key: the key of the model in the models dictionary
            model: the model configuration

        Returns:
            LLM: a VisionLLM for a vision task, an LLM otherwise
        """
        llm_cache_key = f"{model_key}-{task.input_type}"
        if llm_cache_key not in self._llms:
            llm_class = VisionLLM if task.input_type == "vision" else LLM
            self._llms[llm_cache_key] = llm_class(
                model=model.name,
                base_url=self.api.base_url,
                key_required=self.api.key_required,
                token_size_limit=model.context_length,
                options=model.options,
            )
        llm = self._llms[llm_cache_key]
        return llm

    def check_task(
        self,
        task_name: str,
        model_name: Optional[str] = None,
        prompt: Optional[str] = None,
        input_text: Optional[str] = None,
    ) -> List[TaskCheck]:
        """
        check the configuration of a task without performing it;
        the checks end with the first one that fails

        Args:
            task_name: Key of the task in configuration.
            model_name: Optional override for the model key.
            prompt: the prompt for the round trip, a minimal one if None
            input_text: optional document to check against the size limit

        Returns:
            List[TaskCheck]: the checks configuration, endpoint, model,
            round trip and limits
        """
        checks: List[TaskCheck] = []
        try:
            task, model_key, model = self.get_task_and_model(task_name, model_name)
            message = (
                f"task {task_name}, model {model.name}, input type {task.input_type}"
            )
            checks.append(TaskCheck("configuration", True, message))
            llm = self.get_llm(task, model_key, model)
            if not llm.available():
                raise ValueError("no API key available")
            model_names = [m.id for m in llm.client.models.list()]
            message = f"{self.api.base_url} lists {len(model_names)} models"
            checks.append(TaskCheck("endpoint", True, message))
            if model.name not in model_names:
                raise ValueError(f"{model.name} is not listed by the endpoint")
            checks.append(TaskCheck("model", True, f"{model.name} is listed"))
            if prompt is None:
                prompt = self.TEST_PROMPT
            reply = llm.ask_prompt(
                prompt_text=prompt, model=model.name, log_prompt=task.log_prompts
            )
            message = f"{prompt} → {reply.response} ({reply.duration:.1f} s, {reply.tokens} tokens)"
            checks.append(TaskCheck("round trip", True, message))
            message = f"{llm.token_size_limit} tokens, {llm.char_size_limit} characters"
            if input_text is not None:
                size = len(task.prompt or "") + len(input_text)
                if size > llm.char_size_limit:
                    raise ValueError(
                        f"{message}: the input with {size} characters does not fit"
                    )
                message = f"{message}: the input with {size} characters fits"
            checks.append(TaskCheck("limits", True, message))
        except Exception as ex:
            names = ["configuration", "endpoint", "model", "round trip", "limits"]
            checks.append(TaskCheck(names[len(checks)], False, str(ex)))
        return checks

    def perform_task(
        self,
        task_name: str,
        model_name: Optional[str] = None,
        prompt_override: Optional[str] = None,
        params: Dict[str, Any] = None,
        log_prompts: Optional[bool] = None,
        on_chunk: Optional[Callable[[str, bool], None]] = None,
    ) -> str:
        """
        Execute a configured AI task.

        Args:
            task_name: Key of the task in configuration.
            model_name: Optional override for the model key.
            prompt_override: Optional override for the prompt text.
            params: Additional parameters (e.g., image_path).
            log_prompts: Optional override for the prompt logging of the task.
            on_chunk: Optional callback for partial output of text tasks, see LLM.ask_prompt.

        Returns:
            str: The response text from the LLM.
        """
        if params is None:
            params = {}

        response: str = ""

        task, model_key, model = self.get_task_and_model(task_name, model_name)
        llm = self.get_llm(task, model_key, model)

        # Execute request
        prompt_text = prompt_override if prompt_override is not None else task.prompt
        if log_prompts is None:
            log_prompts = task.log_prompts

        if task.input_type == "vision":
            if "image_path" not in params:
                raise ValueError(
                    f"Vision task '{task_name}' requires 'image_path' parameter"
                )
            response = llm.analyze_image(
                image_path=params["image_path"],
                prompt_text=prompt_text,
                temperature=task.temperature,
                system=task.system,
                log_prompt=log_prompts,
            )
        else:
            temperature = task.temperature
            if temperature is None:
                temperature = LLM.DEFAULT_TEMPERATURE
            stream_args = {"on_chunk": on_chunk} if on_chunk else {}
            response = llm.ask(
                prompt_text=prompt_text,
                model=model.name,
                temperature=temperature,
                system=task.system,
                log_prompt=log_prompts,
                **stream_args,
            )

        return response
