-- Run through psql as the deployment administrator after Study migrations.
-- Create LOGIN roles and set their passwords through the deployment secret store first.
-- psql variables: study_role, index_role. The legacy worker uses the existing deployment role during drain.
\set ON_ERROR_STOP on
BEGIN;

GRANT USAGE ON SCHEMA public TO :"study_role", :"index_role";
CREATE SCHEMA IF NOT EXISTS document_index AUTHORIZATION :"index_role";
ALTER ROLE :"index_role" SET search_path TO document_index, public;

-- Study keeps its application data privileges. Index runtime credentials cannot access catalog tables.
SELECT format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.%I TO %I', tablename, :'study_role')
FROM pg_tables
WHERE schemaname = 'public' AND tablename NOT IN ('kg_nodes', 'kg_edges')
\gexec
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"study_role";

-- Preserve all existing graph rows in place. Graph rows refer to Study entities by ID across the boundary.
ALTER TABLE public.kg_edges DROP CONSTRAINT IF EXISTS kg_edges_document_id_fkey;
ALTER TABLE public.kg_edges DROP CONSTRAINT IF EXISTS kg_edges_owner_id_fkey;
ALTER TABLE public.kg_nodes DROP CONSTRAINT IF EXISTS kg_nodes_document_id_fkey;
ALTER TABLE public.kg_nodes DROP CONSTRAINT IF EXISTS kg_nodes_owner_id_fkey;
ALTER TABLE public.kg_nodes OWNER TO :"index_role";
ALTER TABLE public.kg_edges OWNER TO :"index_role";
REVOKE ALL ON public.kg_edges, public.kg_nodes FROM :"study_role", PUBLIC;

COMMIT;
