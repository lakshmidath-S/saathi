"""P-0 feasibility probe: Agent(llm=FunctionModel(fn), browser=Browser(cdp_url=...), judge=False)."""

import asyncio
import os
import socket

os.environ['ANONYMIZED_TELEMETRY'] = 'false'

from playwright.async_api import async_playwright
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from browser_use import Agent, Browser


def _free_port() -> int:
	with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
		s.bind(('127.0.0.1', 0))
		return s.getsockname()[1]


async def main() -> None:
	port = _free_port()
	turns = 0
	seen_messages: list = []

	def fn(messages: list, info: AgentInfo) -> ModelResponse:
		nonlocal turns
		turns += 1
		seen_messages.append(messages)
		if turns == 1:
			return ModelResponse(parts=[ToolCallPart('python', {'code': 'print("page_info:", page_info())'})])
		return ModelResponse(parts=[ToolCallPart('finish', {'success': True, 'result': 'ok'})])

	async with async_playwright() as p:
		pw_browser = await p.chromium.launch(headless=True, args=[f'--remote-debugging-port={port}', '--no-sandbox'])
		page = await pw_browser.new_page()
		await page.set_content('<title>P0 Ready</title><h1>hello</h1>')
		try:
			agent = Agent(task='x', llm=FunctionModel(fn), browser=Browser(cdp_url=f'http://127.0.0.1:{port}'), judge=False)
			result = await agent.run()
			print('status:', result.status, 'is_done:', result.is_done(), 'is_successful:', result.is_successful())
			print('final_result:', result.final_result(), 'steps:', result.steps, 'turns:', turns, 'error:', result.error)
			if len(seen_messages) >= 2:
				last_msg = seen_messages[-1][-1]
				print('turn2_last_message:', repr(last_msg)[:500])
		finally:
			await pw_browser.close()


if __name__ == '__main__':
	asyncio.run(main())
