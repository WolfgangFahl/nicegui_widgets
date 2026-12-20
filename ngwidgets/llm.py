"""
Created on 2023-06-23
Updated on 2025-11-26 to support openrouter and clean up structure

@author: wf
"""

import base64
import json
import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Optional

from openai import OpenAI

from ngwidgets.base_llm import BaseLLM, Prompt, Prompts


class LLM(BaseLLM):
    """
    Large Language Model access wrapper via openai-python library.
    Supports OpenAI and OpenRouter (via base_url).
    """

    # Define a dictionary that maps models to their size limits
    MODEL_SIZE_LIMITS = {
        "gpt-3.5-turbo": 4096,
        "gpt-4o-mini": 128000,
        "google/gemini-2.0-flash-001": 1000000,
        "anthropic/claude-3.5-sonnet": 200000,
    }

    # Define a constant for the average token character length
    AVERAGE_TOKEN_CHAR_LEN = 4
    DEFAULT_MODEL = "gpt-4o-mini"
    DEFAULT_TEMPERATURE = 0.7
    # placeholder the client needs for an endpoint without API key
    NO_KEY = "no-key-required"

    def __init__(
        self,
        api_key: str = None,
        model: str = DEFAULT_MODEL,
        force_key: bool = False,
        prompts_filepath: str = None,
        base_url: str = None,
        key_required: bool = True,
        token_size_limit: int = None,
        options: dict = None,
    ):
        """
        constructor

        Args:
            api_key(str): the access key
            model(str): the model to use
            force_key(bool): if True, raise ValueError if no key is available
            prompts_filepath(str): the filepath for the prompt logging
            base_url(str): custom base URL (e.g. https://openrouter.ai/api/v1)
            key_required(bool): if False the endpoint needs no API key
                and no key is looked up
            token_size_limit(int): the size limit in tokens, if None the
                limit of MODEL_SIZE_LIMITS for the model
            options(dict): endpoint options that are sent with the body
                of every request
        """
        self.client = None
        self.model = model
        if token_size_limit is None:
            token_size_limit = LLM.MODEL_SIZE_LIMITS.get(model, 4096)
        self.token_size_limit = token_size_limit
        self.char_size_limit = self.token_size_limit * LLM.AVERAGE_TOKEN_CHAR_LEN
        self.base_url = base_url
        self.key_required = key_required
        self.options = options

        # Resolve API Key
        if key_required:
            self.api_key = self.get_api_key(api_key)
        else:
            self.api_key = api_key or LLM.NO_KEY

        if self.api_key is None:
            if force_key:
                raise ValueError(
                    "No API key found. Please set 'OPENAI_API_KEY' (or 'OPENROUTER_API_KEY') or check config files."
                )
            else:
                return

        # Initialize Client
        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url)

        # Setup Prompts Logging
        self.prompts_filepath = self._get_prompts_filepath(prompts_filepath)

        if self.prompts_filepath and self.prompts_filepath.is_file():
            self.prompts = Prompts.load_from_yaml_file(
                str(self.prompts_filepath)
            )  # @UndefinedVariable
        else:
            self.prompts = Prompts()

    @classmethod
    def get_config_dir(cls) -> Path:
        """
        get the directory for the AI tasks configuration and the prompt logs

        Returns:
            Path: ~/.ai_tasks
        """
        config_dir = Path.home() / ".ai_tasks"
        return config_dir

    def _is_openrouter(self) -> bool:
        """Check if current configuration is pointing to OpenRouter"""
        return self.base_url and "openrouter" in self.base_url

    def get_api_key(self, api_key: str) -> str:
        """
        Resolve the API key from arguments, environment variables, or configuration files.
        Prioritizes OpenRouter sources if base_url indicates OpenRouter usage.
        """
        if api_key:
            return api_key

        if self._is_openrouter():
            return self._get_openrouter_key()

        return self._get_openai_key()

    def _get_openrouter_key(self) -> str:
        """
        Retrieve OpenRouter API key from environment or config file.
        """
        # Check Env
        key = os.getenv("OPENROUTER_API_KEY")
        if key:
            return key

        # Check File
        key_file = Path.home() / ".openrouter" / "apikey.txt"
        if key_file.is_file():
            return key_file.read_text().strip()

        return None

    def _get_openai_key(self) -> str:
        """
        Retrieve Standard OpenAI API key from environment or config file.
        """
        # Check Env
        key = os.getenv("OPENAI_API_KEY")
        if key:
            return key

        # Check File
        json_file = Path.home() / ".openai" / "openai_api_key.json"
        if json_file.is_file():
            try:
                with open(json_file, "r") as file:
                    data = json.load(file)
                    return data.get("OPENAI_API_KEY")
            except Exception:
                pass
        return None

    def _get_prompts_filepath(self, filepath_arg: str) -> Path:
        """
        Determine the file path for logging prompts.
        """
        if filepath_arg:
            return Path(filepath_arg)

        date_str = datetime.now().strftime("%Y-%m-%d")
        default_filename = f"prompts_{date_str}.yaml"
        config_dir = LLM.get_config_dir()
        if not config_dir.exists():
            config_dir.mkdir(parents=True, exist_ok=True)
        return config_dir / default_filename

    def _get_extra_headers(self) -> dict:
        """Get extra headers for OpenRouter if applicable"""
        if self._is_openrouter():
            return {
                "HTTP-Referer": "https://github.com/WolfgangFahl/ngwidgets",
                "X-Title": "ngwidgets",
            }
        return None

    def available(self):
        """
        check availability of API by making sure there is an api_key
        """
        return self.client is not None

    def get_messages(self, content, system: str = None) -> list:
        """
        get the messages of a request

        Args:
            content: the content of the user message
            system(str): optional system message

        Returns:
            list: the system message if given and the user message
        """
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": content})
        return messages

    def ask(
        self,
        prompt_text: str,
        model: str = None,
        temperature: float = DEFAULT_TEMPERATURE,
        system: str = None,
        log_prompt: bool = True,
        on_chunk: Optional[Callable[[str, bool], None]] = None,
    ) -> str:
        """
        ask a prompt

        Args:
            prompt_text(str): the prompt
            model(str): the model to use, the model of this LLM if None
            temperature(float): the sampling temperature
            system(str): optional system message
            log_prompt(bool): if False the prompt is not added to the prompt log
            on_chunk(Callable): optional callback for partial output, see ask_prompt

        Returns:
            str: the response of the model
        """
        prompt = self.ask_prompt(
            prompt_text=prompt_text,
            model=model,
            temperature=temperature,
            system=system,
            log_prompt=log_prompt,
            on_chunk=on_chunk,
        )
        result = prompt.response
        return result

    def _stream(self, request: dict, on_chunk: Callable[[str, bool], None]) -> tuple:
        """
        perform the given request with streaming

        Args:
            request(dict): the chat completion request
            on_chunk(Callable): called with each text and whether it is reasoning

        Returns:
            tuple: the complete answer and a record with model and usage
        """
        parts = []
        total_tokens = 0
        model = request["model"]
        stream = self.client.chat.completions.create(
            stream=True, stream_options={"include_usage": True}, **request
        )
        for chunk in stream:
            model = chunk.model or model
            if chunk.usage:
                total_tokens = chunk.usage.total_tokens
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            reasoning = getattr(delta, "reasoning", None) or getattr(
                delta, "reasoning_content", None
            )
            if reasoning:
                on_chunk(reasoning, True)
            if delta.content:
                parts.append(delta.content)
                on_chunk(delta.content, False)
        record = SimpleNamespace(
            model=model, usage=SimpleNamespace(total_tokens=total_tokens)
        )
        return "".join(parts), record

    def ask_prompt(
        self,
        prompt_text: str,
        model: str = None,
        temperature: float = DEFAULT_TEMPERATURE,
        system: str = None,
        log_prompt: bool = True,
        on_chunk: Optional[Callable[[str, bool], None]] = None,
    ) -> Prompt:
        """
        ask a prompt and get the prompt record

        Args:
            prompt_text(str): the prompt
            model(str): the model to use, the model of this LLM if None
            temperature(float): the sampling temperature
            system(str): optional system message
            log_prompt(bool): if False the prompt is not added to the prompt log
            on_chunk(Callable): optional callback for partial output, if given the
                response is streamed and on_chunk is called with each text and
                True if the text is reasoning of the model, False if it is the answer

        Returns:
            Prompt: the prompt with response, duration and token count
        """
        if len(prompt_text) > self.char_size_limit:
            raise ValueError(
                f"Prompt exceeds size limit of {self.char_size_limit} characters."
            )
        if model is None:
            model = self.model

        start_time = datetime.now()

        request = dict(
            model=model,
            messages=self.get_messages(prompt_text, system),
            temperature=temperature,
            extra_headers=self._get_extra_headers(),
            extra_body=self.options,
        )
        if on_chunk is None:
            chat_completion = self.client.chat.completions.create(**request)
            result = chat_completion.choices[0].message.content
        else:
            result, chat_completion = self._stream(request, on_chunk)
        new_prompt = Prompt.from_chat(
            prompt_text,
            result,
            chat_completion,
            start_time,
            model,
            temperature=temperature,
        )
        if log_prompt:
            self.prompts.add_to_filepath(new_prompt, self.prompts_filepath)
        return new_prompt


class VisionLLM(LLM):
    """
    Extension of LLM class to handle image analysis
    """

    def __init__(
        self,
        api_key: str = None,
        model="gpt-4o-mini",
        force_key: bool = False,
        base_url: str = None,
        key_required: bool = True,
        token_size_limit: int = None,
        options: dict = None,
    ):
        super().__init__(
            api_key=api_key,
            model=model,
            force_key=force_key,
            base_url=base_url,
            key_required=key_required,
            token_size_limit=token_size_limit,
            options=options,
        )

    def analyze_image(
        self,
        image_path: str,
        prompt_text: str,
        auth: dict = None,
        temperature: float = None,
        system: str = None,
        log_prompt: bool = True,
    ) -> str:
        """
        Analyze an image with a given prompt

        Args:
            image_path(str): the path or url of the image
            prompt_text(str): the prompt
            auth(dict): optional username and password for an image url
            temperature(float): the sampling temperature,
                the default of the endpoint if None
            system(str): optional system message
            log_prompt(bool): if False the prompt is not added to the prompt log

        Returns:
            str: the response of the model
        """
        start_time = datetime.now()
        if image_path.startswith("http"):
            if auth:
                url_parts = image_path.split("://", 1)
                image_url = f"{url_parts[0]}://{auth['username']}:{auth['password']}@{url_parts[1]}"
            else:
                image_url = image_path
            image_content = {"type": "image_url", "image_url": {"url": image_url}}
        else:
            if not os.path.exists(image_path):
                return f"Error: Image path '{image_path}' does not exist."

            with open(image_path, "rb") as image_file:
                image_base64 = base64.b64encode(image_file.read()).decode("utf-8")
                image_content = {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"},
                }

        content = [{"type": "text", "text": prompt_text}, image_content]
        request = {
            "model": self.model,
            "messages": self.get_messages(content, system),
            "extra_headers": self._get_extra_headers(),
            "extra_body": self.options,
        }
        if temperature is not None:
            request["temperature"] = temperature
        chat_completion = self.client.chat.completions.create(**request)

        result = chat_completion.choices[0].message.content
        new_prompt = Prompt.from_chat(
            prompt_text,
            result,
            chat_completion,
            start_time,
            self.model,
            image_path=image_path,
        )
        if log_prompt:
            self.prompts.add_to_filepath(new_prompt, self.prompts_filepath)

        return result
