import json
import os
import urllib.request
from datetime import datetime, timedelta

# Simple in-memory storage for Lambda (replace with DynamoDB for production)
task_storage = []


def lambda_handler(event, context):
    """Main Lambda handler for goal visualization app"""
    headers = {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Headers': 'Content-Type',
        'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
        'Content-Type': 'application/json'
    }

    if event.get('httpMethod') == 'OPTIONS':
        return {'statusCode': 200, 'headers': headers, 'body': ''}

    path = event.get('path', '/') or '/'
    method = event.get('httpMethod', 'GET')

    if path in ('/', ''):
        return serve_index()
    elif path == '/analyze' and method == 'POST':
        return analyze_tasks(event)
    elif path == '/complete-task' and method == 'POST':
        return complete_task(event)
    elif path == '/task-stats':
        return get_task_stats()
    else:
        return {
            'statusCode': 404,
            'headers': headers,
            'body': json.dumps({'error': 'Not found'})
        }


def serve_index():
    """Serve the main index page with integrated dashboard"""
    try:
        with open('templates/index.html', 'r') as f:
            html_content = f.read()

        return {
            'statusCode': 200,
            'headers': {
                'Content-Type': 'text/html',
                'Access-Control-Allow-Origin': '*'
            },
            'body': html_content
        }
    except FileNotFoundError:
        return {
            'statusCode': 500,
            'headers': {'Content-Type': 'application/json'},
            'body': json.dumps({'error': 'Index template not found'})
        }


def parse_tasks(tasks_input):
    """Accept tasks as a JSON array (web frontend) or newline-separated text."""
    if isinstance(tasks_input, list):
        return [str(task).strip() for task in tasks_input if str(task).strip()]
    return [task.strip() for task in str(tasks_input).split('\n') if task.strip()]


def analyze_tasks(event):
    """Analyze tasks via OpenAI/Gemini and return visualization data"""
    cors = {'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*'}
    try:
        body = json.loads(event.get('body', '{}'))
        goal = body.get('goal', '')
        tasks = parse_tasks(body.get('tasks', ''))

        if not goal or not tasks:
            return {
                'statusCode': 400,
                'headers': cors,
                'body': json.dumps({'error': 'Goal and tasks are required'})
            }

        analyzed_tasks = get_ai_analysis(goal, tasks)

        return {
            'statusCode': 200,
            'headers': cors,
            'body': json.dumps({'analyzed_tasks': analyzed_tasks})
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': cors,
            'body': json.dumps({'error': f'Analysis failed: {str(e)}'})
        }


def create_analysis_prompt(goal, tasks):
    """Create the prompt for AI analysis"""
    task_list = '\n'.join([f"{i+1}. {task}" for i, task in enumerate(tasks)])

    return f"""
You are a strategic project manager AI. Analyze these tasks for the goal: "{goal}"

Tasks to analyze:
{task_list}

For each task, provide detailed analysis including comparative insights:
- impact: Score 1-10 (how directly this contributes to the goal)
- effort: Score 1-10 (time/difficulty required)
- emoji: Single relevant emoji
- justification: Detailed explanation covering why this task has its impact level,
  what outcomes it enables, and how it connects to achieving the objective
- comparison: Explain how this task compares to others in the list
- ranking_reason: Brief explanation of where this task should rank overall and why

Return ONLY a JSON array with this exact format:
[
  {{
    "task_name": "exact task text",
    "impact": 8,
    "effort": 6,
    "emoji": "💼",
    "justification": "...",
    "comparison": "...",
    "ranking_reason": "..."
  }}
]
"""


def _http_json(url, payload, headers=None, timeout=8):
    """POST JSON via urllib (stdlib only) and return the parsed response."""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', **(headers or {})},
        method='POST'
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8', 'replace')[:300]
        raise Exception(f'HTTP {e.code}: {detail}')


def call_openai_api(goal, tasks, api_key):
    """Call OpenAI chat completions API for task analysis"""
    last_error = None
    for model in os.getenv('OPENAI_MODELS', 'gpt-5-mini,gpt-5.1-mini,gpt-4.1-mini,gpt-4o-mini').split(','):
        try:
            response = _http_json(
                'https://api.openai.com/v1/chat/completions',
                {
                    'model': model,
                    'messages': [{'role': 'user', 'content': create_analysis_prompt(goal, tasks)}],
                    'temperature': 0.7
                },
                headers={'Authorization': f'Bearer {api_key}'}
            )
            return parse_ai_response(response['choices'][0]['message']['content'])
        except Exception as e:
            last_error = e
            print(f'OpenAI model {model} failed: {e}')
    raise last_error


def call_gemini_api(goal, tasks, api_key):
    """Call Gemini generateContent API for task analysis"""
    last_error = None
    for model in os.getenv('GEMINI_MODELS', 'gemini-3.8-flash,gemini-2.5-flash,gemini-2.0-flash').split(','):
        try:
            response = _http_json(
                f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}',
                {'contents': [{'parts': [{'text': create_analysis_prompt(goal, tasks)}]}]}
            )
            return parse_ai_response(response['candidates'][0]['content']['parts'][0]['text'])
        except Exception as e:
            last_error = e
            print(f'Gemini model {model} failed: {e}')
    raise last_error


def parse_ai_response(content):
    """Parse the AI response and extract the JSON array"""
    content = content.strip()
    if content.startswith('```json'):
        content = content[7:]
    if content.endswith('```'):
        content = content[:-3]
    try:
        return json.loads(content.strip())
    except Exception as e:
        raise Exception(f'Failed to parse AI response: {e}')


def get_ai_analysis(goal, tasks):
    """Try OpenAI, then Gemini; fall back to simple heuristic scoring."""
    openai_key = os.getenv('OPENAI_API_KEY')
    if openai_key:
        try:
            return call_openai_api(goal, tasks, openai_key.strip("'\""))
        except Exception as e:
            print(f'OpenAI API failed: {e}')

    gemini_key = os.getenv('GEMINI_API_KEY')
    if gemini_key:
        try:
            return call_gemini_api(goal, tasks, gemini_key.strip("'\""))
        except Exception as e:
            print(f'Gemini API failed: {e}')

    print('No API keys or all AI calls failed, using fallback')
    return get_fallback_analysis(goal, tasks)


def get_fallback_analysis(goal, tasks):
    """Deterministic heuristic fallback when AI APIs are unavailable"""
    import hashlib
    import random

    content_hash = hashlib.md5((goal + ''.join(tasks)).encode()).hexdigest()
    random.seed(content_hash)

    emojis = ["📋", "💼", "📚", "🔧", "💡", "🎯", "🚀", "⚡", "🎨", "🔍", "📝", "💻", "🌟", "🏆", "🔥"]

    analyzed = []
    for i, task in enumerate(tasks):
        analyzed.append({
            'task_name': task,
            'impact': random.randint(3, 9),
            'effort': random.randint(2, 8),
            'emoji': emojis[i % len(emojis)],
            'justification': '⚠️ AI analysis not available. Add OPENAI_API_KEY or GEMINI_API_KEY to the Lambda environment for detailed insights.',
            'comparison': '⚠️ Task comparison requires AI analysis.',
            'ranking_reason': '⚠️ Strategic ranking requires AI analysis.'
        })
    return analyzed


def complete_task(event):
    """Mark a task as complete (in-memory; resets on cold start)"""
    cors = {'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*'}
    try:
        body = json.loads(event.get('body', '{}'))
        task_name = body.get('task_name', '')
        goal = body.get('goal', '')
        impact_score = body.get('impact_score', 0)
        effort_score = body.get('effort_score', 0)

        if not task_name or not goal:
            return {
                'statusCode': 400,
                'headers': cors,
                'body': json.dumps({'error': 'Task name and goal are required'})
            }

        completion = {
            'id': len(task_storage) + 1,
            'task_name': task_name,
            'goal': goal,
            'completed_at': datetime.utcnow().isoformat(),
            'impact_score': impact_score,
            'effort_score': effort_score
        }
        task_storage.append(completion)

        return {
            'statusCode': 200,
            'headers': cors,
            'body': json.dumps({'message': 'Task completed successfully', 'task': completion})
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': cors,
            'body': json.dumps({'error': f'Failed to complete task: {str(e)}'})
        }


def get_task_stats():
    """Aggregate task completion statistics from in-memory storage"""
    cors = {'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*'}
    try:
        daily_data = {}
        for completion in task_storage:
            date_key = completion['completed_at'][:10]
            entry = daily_data.setdefault(date_key, {'date': date_key, 'count': 0, 'tasks': []})
            entry['count'] += 1
            entry['tasks'].append({
                'task_name': completion['task_name'],
                'goal': completion['goal'],
                'impact_score': completion['impact_score']
            })

        goal_stats = {}
        for completion in task_storage:
            goal_stats[completion['goal']] = goal_stats.get(completion['goal'], 0) + 1

        date_set = set(daily_data.keys())
        current_streak = calculate_current_streak(date_set)
        longest_streak = calculate_longest_streak(date_set)

        return {
            'statusCode': 200,
            'headers': cors,
            'body': json.dumps({
                'daily_data': list(daily_data.values()),
                'total_tasks': len(task_storage),
                'unique_days': len(date_set),
                'current_streak': current_streak,
                'longest_streak': longest_streak,
                'goal_stats': goal_stats
            })
        }

    except Exception as e:
        return {
            'statusCode': 500,
            'headers': cors,
            'body': json.dumps({'error': f'Failed to get stats: {str(e)}'})
        }


def calculate_current_streak(date_set):
    """Consecutive days (ending today or yesterday) with completed tasks"""
    today = datetime.utcnow().date()
    if today.isoformat() not in date_set:
        today -= timedelta(days=1)
    streak = 0
    while today.isoformat() in date_set:
        streak += 1
        today -= timedelta(days=1)
    return streak


def calculate_longest_streak(date_set):
    """Longest run of consecutive days with completed tasks"""
    dates = sorted(datetime.strptime(d, '%Y-%m-%d').date() for d in date_set)
    longest = current = 0
    prev = None
    for d in dates:
        current = current + 1 if (prev and d - prev == timedelta(days=1)) else 1
        longest = max(longest, current)
        prev = d
    return longest
