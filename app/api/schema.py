"""Machine-readable HTTP and CLI descriptions derived from their live definitions."""
import argparse
import ast
import re
from fastapi import APIRouter,Request
from app.cli import parser
from app.config import ROOT

VERSION='0.2.6'
router=APIRouter(prefix='/api')


def cli_commands():
    commands=[]
    def visit(node,path,hint=''):
        sub=next((a for a in node._actions if isinstance(a,argparse._SubParsersAction)),None)
        if sub:
            helps={action.dest:action.help for action in sub._choices_actions}
            for name,child in sub.choices.items():visit(child,path+[name],helps.get(name,''))
            return
        properties={};required=[];arguments=[]
        for action in node._actions:
            if action.dest in ('help','json'):continue
            if isinstance(action,argparse._StoreTrueAction) or isinstance(action,argparse._StoreFalseAction):kind='boolean'
            elif action.type is int:kind='integer'
            elif action.type is float:kind='number'
            else:kind='string'
            repeatable=isinstance(action,argparse._AppendAction)
            spec={'type':'array' if repeatable else kind}
            if repeatable:spec['items']={'type':kind}
            if action.choices:spec['enum']=list(action.choices)
            if action.default is not None and action.default!=argparse.SUPPRESS:spec['default']=action.default
            if action.help:spec['description']=action.help
            if hasattr(action,'content_schema'):spec['content_schema']=action.content_schema
            properties[action.dest]=spec
            argument={**spec,'name':action.dest,
                'location':'option' if action.option_strings else 'positional',
                'required':bool(action.required)}
            if action.option_strings:argument['flags']=action.option_strings
            arguments.append(argument)
            if action.required:required.append(action.dest)
        commands.append({'command':'dispatch '+' '.join(path),
            'description':node.description or hint or getattr(node,'help',None) or '',
            'parameters':{'type':'object','properties':properties,'required':required},
            'arguments':arguments,'supports_json':True})
    visit(parser(),[])
    return commands


@router.get('/schema')
def describe(request:Request):
    document=request.app.openapi()
    endpoints=[]
    for path,methods in document['paths'].items():
        if '{path:path}' in path:continue
        for method,spec in methods.items():
            if method.upper() not in ('GET','POST','PATCH','DELETE','PUT'):continue
            endpoints.append({'method':method.upper(),'path':path,'operation_id':spec.get('operationId'),
                'parameters':spec.get('parameters',[]),'request_body':spec.get('requestBody'),
                'responses':spec.get('responses',{})})
    codes=set()
    for source in (ROOT/'app').rglob('*.py'):
        text=source.read_text(encoding='utf-8')
        codes.update(re.findall(r"E_[A-Z][A-Z_]+",text))
        for node in ast.walk(ast.parse(text)):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='AppError' and len(node.args)>1:
                value=node.args[1]
                if isinstance(value,ast.Constant) and isinstance(value.value,str):
                    codes.add(value.value if value.value.startswith('E_') else 'E_'+value.value)
    return {'version':VERSION,'commands':cli_commands(),'endpoints':endpoints,
            'schemas':document.get('components',{}).get('schemas',{}),'error_codes':sorted(codes),
            'error_schema':{'type':'object','required':['code','message','detail'],
                'properties':{'code':{'type':'string'},'message':{'type':'string'},'detail':{'type':'object'}}},
            'exit_codes':{'0':'success','1':'connection_or_service_error','2':'usage_or_input_error','3':'job_failed_or_timeout'}}
