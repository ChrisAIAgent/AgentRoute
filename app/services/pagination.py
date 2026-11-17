from sqlalchemy import select,func


def page(db,model,statement,serialize,limit,offset):
    total=db.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    return {'items':[serialize(row) for row in db.scalars(statement.offset(offset).limit(limit))],
            'total':total,'limit':limit,'offset':offset}
