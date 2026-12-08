"""Bounded numeric spreadsheet arithmetic. No eval, macros, external references or code."""
import ast
import re
from decimal import Decimal, InvalidOperation


def number(value):
    text=str(value).strip().replace(',','').replace('，','').replace('￥','').replace('¥','')
    try:
        result=Decimal(text.rstrip('%'))
        if text.endswith('%'):result/=100
        return result if result.is_finite() and result.adjusted()<=18 else None
    except InvalidOperation:return None


def coordinates(ref):
    match=re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,3})',ref)
    if not match:raise ValueError('无效单元格引用')
    column=0
    for char in match[1]:column=column*26+ord(char)-64
    row=int(match[2])
    if row>5000 or column>100:raise ValueError('公式引用越界')
    return row-1,column-1


def resolve_formulas(grid):
    if sum(str(value).strip().startswith('=') for row in grid for value in row)>10000:
        raise ValueError('单次最多安全计算10000个公式单元格')
    memo={};errors=[];formula_count=0;steps=0
    def cell(r,c,stack):
        nonlocal steps
        steps+=1
        if steps>200000:raise ValueError('公式计算量超过安全上限')
        key=(r,c)
        if key in memo:return memo[key]
        if key in stack or len(stack)>40:raise ValueError('循环或过深的公式引用')
        if r<0 or r>=len(grid) or c<0 or c>=len(grid[r]):raise ValueError('公式引用空白或越界')
        raw=str(grid[r][c]).strip()
        if not raw.startswith('='):
            value=number(raw)
            if value is None:raise ValueError('公式引用非数值或空白单元格')
            return value
        formula=raw[1:].upper().replace('$','')
        if len(formula)>512:raise ValueError('公式过长')
        nested=stack|{key}
        def sum_range(match):
            r1,c1=coordinates(match[1]);r2,c2=coordinates(match[2])
            if r2<r1 or c2<c1 or (r2-r1+1)*(c2-c1+1)>10000:raise ValueError('SUM范围无效或过大')
            total=Decimal(0)
            for y in range(r1,r2+1):
                for x in range(c1,c2+1):
                    if y<len(grid) and x<len(grid[y]) and str(grid[y][x]).strip():total+=cell(y,x,nested)
            return '('+format(total,'f')+')'
        formula=re.sub(r'SUM\(\s*([A-Z]{1,3}[1-9][0-9]{0,3})\s*:\s*([A-Z]{1,3}[1-9][0-9]{0,3})\s*\)',sum_range,formula)
        tree=ast.parse(formula,mode='eval')
        if sum(1 for _ in ast.walk(tree))>100:raise ValueError('公式节点过多')
        def walk(node):
            if isinstance(node,ast.Expression):return walk(node.body)
            if isinstance(node,ast.Constant) and type(node.value) in (int,float):
                value=number(node.value)
                if value is None:raise ValueError('数值超限')
                return value
            if isinstance(node,ast.Name):return cell(*coordinates(node.id),nested)
            if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
                value=walk(node.operand);return -value if isinstance(node.op,ast.USub) else value
            if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
                a,b=walk(node.left),walk(node.right)
                if isinstance(node.op,ast.Add):return a+b
                if isinstance(node.op,ast.Sub):return a-b
                if isinstance(node.op,ast.Mult):return a*b
                if not b:raise ValueError('公式分母为零')
                return a/b
            raise ValueError('仅支持数值、同表单元格引用、加减乘除和SUM矩形范围')
        value=walk(tree)
        if not value.is_finite() or value.adjusted()>18:raise ValueError('结果数值超限')
        memo[key]=value;return value
    output=[list(row) for row in grid]
    for r,row in enumerate(grid):
        for c,raw in enumerate(row):
            if str(raw).strip().startswith('='):
                formula_count+=1
                try:output[r][c]=format(cell(r,c,set()),'f')
                except (ValueError,SyntaxError,ArithmeticError,RecursionError):
                    output[r][c]='';errors.append({'row':r+1,'column':c+1,'reason':'公式不支持、引用无效或无法安全计算'})
    return output,{'resolved_formulas':formula_count-len(errors),'formula_errors':errors}
