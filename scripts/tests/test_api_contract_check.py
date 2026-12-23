from scripts.api_contract_check import find_breaking_changes


def test_openapi_contract_allows_additive_path_and_property():
    previous = {
        'paths': {'/api/items/': {'get': {'responses': {'200': {}}}}},
        'components': {'schemas': {'Item': {'type': 'object', 'properties': {'name': {'type': 'string'}}}}},
    }
    current = {
        'paths': {
            '/api/items/': {'get': {'responses': {'200': {}}}},
            '/api/items/{id}/': {'get': {'responses': {'200': {}}}},
        },
        'components': {'schemas': {'Item': {'type': 'object', 'properties': {
            'name': {'type': 'string'}, 'label': {'type': 'string'},
        }}}},
    }

    assert find_breaking_changes(previous, current) == []


def test_openapi_contract_allows_new_required_read_only_response_property():
    previous = {
        'components': {'schemas': {
            'Item': {
                'type': 'object',
                'properties': {'name': {'type': 'string'}},
                'required': ['name'],
            },
        }},
    }
    current = {
        'components': {'schemas': {
            'Item': {
                'type': 'object',
                'properties': {
                    'name': {'type': 'string'},
                    'status': {'type': 'string', 'readOnly': True},
                },
                'required': ['name', 'status'],
            },
        }},
    }

    assert find_breaking_changes(previous, current) == []


def test_openapi_contract_detects_required_and_removed_changes():
    previous = {
        'paths': {'/api/items/': {'get': {'responses': {'200': {}, '404': {}}}}},
        'components': {'schemas': {'Item': {
            'type': 'object',
            'properties': {'name': {'type': 'string'}, 'old': {'type': 'string'}},
            'required': [],
        }}},
    }
    current = {
        'paths': {'/api/items/': {'get': {
            'parameters': [{'in': 'query', 'name': 'tenant', 'required': True}],
            'responses': {'200': {}},
        }}},
        'components': {'schemas': {'Item': {
            'type': 'object',
            'properties': {'name': {'type': 'integer'}},
            'required': ['name'],
        }}},
    }

    changes = find_breaking_changes(previous, current)

    assert 'required parameter added: GET /api/items/ query:tenant' in changes
    assert 'response status removed: GET /api/items/ 404' in changes
    assert 'required field added: component Item.name' in changes
    assert 'property removed: component Item.old' in changes
    assert 'schema type changed: component Item.name string->integer' in changes


def test_openapi_contract_detects_path_level_and_nested_changes():
    previous = {
        'paths': {'/api/items/{id}/': {
            'parameters': [{'in': 'path', 'name': 'id', 'required': False}],
            'get': {'responses': {'200': {}}},
        }},
        'components': {'schemas': {'Envelope': {
            'type': 'object',
            'properties': {'items': {'type': 'array', 'items': {
                'type': 'object', 'properties': {'state': {'type': 'string', 'enum': ['ok', 'bad']}}
            }}},
        }}},
    }
    current = {
        'paths': {'/api/items/{id}/': {
            'parameters': [{'in': 'path', 'name': 'id', 'required': True}],
            'get': {'responses': {'200': {}}},
        }},
        'components': {'schemas': {'Envelope': {
            'type': 'object',
            'properties': {'items': {'type': 'array', 'items': {
                'type': 'object', 'properties': {'state': {'type': 'string', 'enum': ['ok']}}
            }}},
        }}},
    }

    changes = find_breaking_changes(previous, current)

    assert 'required parameter added: GET /api/items/{id}/ path:id' in changes
    assert 'enum value removed: component Envelope.items[].state=bad' in changes


def test_openapi_contract_accepts_structured_enum_and_ref_rename():
    previous = {
        'components': {'schemas': {
            'Old': {'type': 'object', 'properties': {'state': {'type': 'string'}}},
            'Envelope': {'type': 'object', 'properties': {
                'value': {'$ref': '#/components/schemas/Old'},
                'kind': {'enum': [{'mode': 'a'}, {'mode': 'b'}]},
            }},
        }},
    }
    current = {
        'components': {'schemas': {
            'New': {'type': 'object', 'properties': {'state': {'type': 'string'}}},
            'Old': {'type': 'object', 'properties': {'state': {'type': 'string'}}},
            'Envelope': {'type': 'object', 'properties': {
                'value': {'$ref': '#/components/schemas/New'},
                'kind': {'enum': [{'mode': 'a'}]},
            }},
        }},
    }

    changes = find_breaking_changes(previous, current)

    assert 'schema reference changed' not in '\\n'.join(changes)
    assert "enum value removed: component Envelope.kind={'mode': 'b'}" in changes


def test_openapi_contract_detects_inline_to_ref_type_change():
    previous = {
        'components': {'schemas': {'Envelope': {'type': 'object', 'properties': {
            'value': {'type': 'string'},
        }}}},
    }
    current = {
        'components': {'schemas': {
            'ValueObject': {'type': 'object', 'properties': {'value': {'type': 'string'}}},
            'Envelope': {'type': 'object', 'properties': {
                'value': {'$ref': '#/components/schemas/ValueObject'},
            }},
        }},
    }

    changes = find_breaking_changes(previous, current)

    assert 'schema type changed: component Envelope.value string->object' in changes


def test_openapi_contract_resolves_reference_chains_and_encoded_keys():
    previous = {
        'components': {'schemas': {
            'Final': {'type': 'object', 'properties': {'value': {'type': 'string'}}},
            'Middle': {'$ref': '#/components/schemas/Final'},
            'Encoded Name': {'type': 'string'},
            'Envelope': {'type': 'object', 'properties': {
                'value': {'$ref': '#/components/schemas/Middle'},
                'encoded': {'$ref': '#/components/schemas/Encoded%20Name'},
            }},
        }},
    }
    current = {
        'components': {'schemas': {
            'Final': {'type': 'object', 'properties': {'value': {'type': 'integer'}}},
            'Middle': {'$ref': '#/components/schemas/Final'},
            'Encoded Name': {'type': 'object'},
            'Envelope': {'type': 'object', 'properties': {
                'value': {'$ref': '#/components/schemas/Middle'},
                'encoded': {'$ref': '#/components/schemas/Encoded%20Name'},
            }},

        }},
    }

    changes = find_breaking_changes(previous, current)

    assert 'schema type changed: component Final.value string->integer' in changes
    assert 'schema type changed: component Envelope.encoded string->object' in changes


def test_openapi_contract_detects_inline_request_response_and_parameter_schema_changes():
    previous = {
        'paths': {
            '/items/': {
                'parameters': [{'in': 'query', 'name': 'limit', 'schema': {'type': 'string'}}],
                'post': {
                    'requestBody': {'content': {'application/json': {'schema': {
                        'type': 'object',
                        'properties': {'id': {'type': 'string'}},
                    }}}},
                    'responses': {'200': {'content': {'application/json': {'schema': {
                        'type': 'object',
                        'properties': {'id': {'type': 'string'}},
                    }}}}},
                },
            },
        },
    }
    current = {
        'paths': {
            '/items/': {
                'parameters': [{'in': 'query', 'name': 'limit', 'schema': {'type': 'integer'}}],
                'post': {
                    'requestBody': {'content': {'application/json': {'schema': {
                        'type': 'object',
                        'properties': {'id': {'type': 'integer'}},
                    }}}},
                    'responses': {'200': {'content': {'application/json': {'schema': {
                        'type': 'object',
                        'properties': {'id': {'type': 'integer'}},
                    }}}}},
                },
            },
        },
    }

    changes = find_breaking_changes(previous, current)

    assert 'schema type changed: POST /items/ parameter query:limit string->integer' in changes
    assert 'schema type changed: POST /items/ request body application/json.id string->integer' in changes
    assert 'schema type changed: POST /items/ response 200 application/json.id string->integer' in changes


def test_openapi_contract_detects_tightened_request_constraints():
    previous = {
        'paths': {'/items/': {'post': {
            'parameters': [{'in': 'query', 'name': 'limit', 'schema': {
                'type': 'integer', 'minimum': 0, 'maximum': 100,
            }}],
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {
                    'name': {'type': 'string', 'maxLength': 100},
                    'code': {'type': 'string'},
                },
            }}}},
            'responses': {'200': {}},
        }}},
    }
    current = {
        'paths': {'/items/': {'post': {
            'parameters': [{'in': 'query', 'name': 'limit', 'schema': {
                'type': 'integer', 'minimum': 1, 'maximum': 50,
            }}],
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {
                    'name': {'type': 'string', 'maxLength': 20},
                    'code': {'type': 'string', 'pattern': '^[A-Z]+$'},
                },
            }}}},
            'responses': {'200': {}},
        }}},
    }

    changes = find_breaking_changes(previous, current)

    assert 'validation constraint tightened: POST /items/ parameter query:limit.minimum 0->1' in changes
    assert 'validation constraint tightened: POST /items/ parameter query:limit.maximum 100->50' in changes
    assert 'validation constraint tightened: POST /items/ request body application/json.name.maxLength 100->20' in changes
    assert 'validation pattern changed: POST /items/ request body application/json.code.pattern' in changes


def test_openapi_contract_allows_widened_constraints():
    previous = {
        'components': {'schemas': {'Item': {'type': 'object', 'properties': {
            'name': {'type': 'string', 'maxLength': 10, 'pattern': '^[a-z]+$'},
            'quantity': {'type': 'integer', 'minimum': 1},
        }}}},
    }
    current = {
        'components': {'schemas': {'Item': {'type': 'object', 'properties': {
            'name': {'type': 'string', 'maxLength': 100},
            'quantity': {'type': 'integer', 'minimum': 0},
        }}}},
    }

    assert find_breaking_changes(previous, current) == []


def test_request_response_direction_ignores_inapplicable_read_write_only_fields():
    previous = {
        'paths': {'/items/': {'post': {
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {
                    'server_time': {'type': 'string', 'readOnly': True},
                    'name': {'type': 'string'},
                },
            }}}},
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {
                    'secret': {'type': 'string', 'writeOnly': True},
                    'name': {'type': 'string'},
                },
            }}}}},
        }}},
    }
    current = {
        'paths': {'/items/': {'post': {
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'name': {'type': 'string'}},
            }}}},
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'name': {'type': 'string'}},
            }}}}},
        }}},
    }

    assert find_breaking_changes(previous, current) == []


def test_request_response_direction_keeps_removal_of_wire_visible_fields():
    previous = {
        'paths': {'/items/': {'post': {
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'accepted': {'type': 'string'}},
            }}}},
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'returned': {'type': 'string'}},
            }}}}},
        }}},
    }
    current = {
        'paths': {'/items/': {'post': {
            'requestBody': {'content': {'application/json': {'schema': {'type': 'object'}}}},
            'responses': {'200': {'content': {'application/json': {'schema': {'type': 'object'}}}}},
        }}},
    }

    changes = find_breaking_changes(previous, current)

    assert 'property removed: POST /items/ request body application/json.accepted' in changes
    assert 'property removed: POST /items/ response 200 application/json.returned' in changes


def test_enum_differences_are_compared_in_request_and_response_directions():
    previous = {
        'paths': {'/items/': {'post': {
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'state': {'type': 'string', 'enum': ['old', 'kept']}},
            }}}},
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'state': {'type': 'string', 'enum': ['kept']}},
            }}}}},
        }}},
    }
    current = {
        'paths': {'/items/': {'post': {
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'state': {'type': 'string', 'enum': ['kept', 'new']}},
            }}}},
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'state': {'type': 'string', 'enum': ['kept', 'new']}},
            }}}}},
        }}},
    }

    changes = find_breaking_changes(previous, current)

    assert 'enum value removed: POST /items/ request body application/json.state=old' in changes
    assert 'enum value added: POST /items/ response 200 application/json.state=new' in changes
    assert not any('request body application/json.state=new' in item for item in changes)
    assert not any('response 200 application/json.state=old' in item for item in changes)


def test_removing_request_enum_constraint_is_safe_but_response_is_unbounded():
    previous = {
        'paths': {'/items/': {'post': {
            'parameters': [{'in': 'query', 'name': 'state', 'schema': {'type': 'string', 'enum': ['ready']}}],
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'state': {'type': 'string', 'enum': ['ready']}},
            }}}}},
        }}},
    }
    current = {
        'paths': {'/items/': {'post': {
            'parameters': [{'in': 'query', 'name': 'state', 'schema': {'type': 'string'}}],
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'state': {'type': 'string'}},
            }}}}},
        }}},
    }

    changes = find_breaking_changes(previous, current)

    assert changes == ['enum constraint removed: POST /items/ response 200 application/json.state']


def test_integer_to_number_is_safe_for_requests_and_number_to_integer_for_responses():
    previous = {
        'paths': {'/items/': {'get': {
            'parameters': [{'in': 'query', 'name': 'id', 'schema': {'type': 'integer'}}],
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'value': {'type': 'number'}},
            }}}}},
        }}},
    }
    current = {
        'paths': {'/items/': {'get': {
            'parameters': [{'in': 'query', 'name': 'id', 'schema': {'type': 'number'}}],
            'responses': {'200': {'content': {'application/json': {'schema': {
                'type': 'object', 'properties': {'value': {'type': 'integer'}},
            }}}}},
        }}},
    }

    assert find_breaking_changes(previous, current) == []


def test_new_required_response_property_is_additive():
    previous = {
        'paths': {'/items/': {'get': {'responses': {'200': {'content': {'application/json': {'schema': {
            'type': 'object', 'properties': {'id': {'type': 'integer'}}, 'required': ['id'],
        }}}}}}}},
    }
    current = {
        'paths': {'/items/': {'get': {'responses': {'200': {'content': {'application/json': {'schema': {
            'type': 'object', 'properties': {
                'id': {'type': 'integer'}, 'status': {'type': 'string'},
            }, 'required': ['id', 'status'],
        }}}}}}}},
    }

    assert find_breaking_changes(previous, current) == []


def test_removed_optional_parameter_is_reported():
    previous = {'paths': {'/items/': {'get': {
        'parameters': [{'in': 'query', 'name': 'filter', 'schema': {'type': 'string'}}],
        'responses': {'200': {}},
    }}}}
    current = {'paths': {'/items/': {'get': {'responses': {'200': {}}}}}}

    assert find_breaking_changes(previous, current) == [
        'parameter removed: GET /items/ query:filter',
    ]


def test_additional_properties_restriction_only_breaks_request_schema():
    previous = {'paths': {'/items/': {'post': {
        'requestBody': {'content': {'application/json': {'schema': {'type': 'object'}}}},
        'responses': {'200': {'content': {'application/json': {'schema': {'type': 'object'}}}}},
    }}}}
    current = {'paths': {'/items/': {'post': {
        'requestBody': {'content': {'application/json': {'schema': {
            'type': 'object', 'additionalProperties': False,
        }}}},
        'responses': {'200': {'content': {'application/json': {'schema': {
            'type': 'object', 'additionalProperties': False,
        }}}}},
    }}}}

    assert find_breaking_changes(previous, current) == [
        'additional properties disallowed: POST /items/ request body application/json',
    ]
