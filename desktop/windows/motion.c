// Read the actual MuJoCo 4.1 ABI at compile time. No guessed offsets.
#include <mujoco/mujoco.h>
#include <string.h>
#define API __declspec(dllexport)
_Static_assert(sizeof(mjtNum) == sizeof(double), "double precision required");

API long long size_of_field(mjModel *m, const char *name)
{
#define SIZE(x)                                                                                              \
    if (!strcmp(name, #x))                                                                                   \
    return m->x
    SIZE(nq);
    SIZE(nv);
    SIZE(nu);
    SIZE(nbody);
    SIZE(njnt);
    SIZE(ngeom);
    SIZE(nmocap);
    return -1;
}
API void *model_field(mjModel *m, const char *name)
{
#define FIELD(x)                                                                                             \
    if (!strcmp(name, #x))                                                                                   \
    return m->x
    FIELD(jnt_range);
    FIELD(geom_friction);
    FIELD(geom_bodyid);
    FIELD(jnt_qposadr);
    FIELD(jnt_dofadr);
    FIELD(body_jntadr);
    FIELD(body_mocapid);
    FIELD(opt.gravity);
    return NULL;
}
API void *state_field(mjData *d, const char *name)
{
#define STATE(x)                                                                                             \
    if (!strcmp(name, #x))                                                                                   \
    return d->x
    STATE(qpos);
    STATE(qvel);
    STATE(qacc);
    STATE(ctrl);
    STATE(xipos);
    STATE(qfrc_inverse);
    STATE(qfrc_applied);
    STATE(xfrc_applied);
    STATE(mocap_pos);
    return NULL;
}
API double timestep(mjModel *m)
{
    return m->opt.timestep;
}
API double elapsed(mjData *d)
{
    return d->time;
}
API int count(mjData *d)
{
    return d->ncon;
}
API int warning(mjData *d)
{
    for (int i = 0; i < mjNWARNING; ++i)
        if (d->warning[i].number)
            return 1;
    return 0;
}
API int object_type(int i)
{
    return i == 0 ? mjOBJ_BODY : i == 1 ? mjOBJ_GEOM : mjOBJ_ACTUATOR;
}
API int contact_at(mjData *d, int i, int *pair, double *values)
{
    if (i < 0 || i >= d->ncon)
        return 0;
    mjContact *c = &d->contact[i];
    memcpy(pair, c->geom, 2 * sizeof(int));
    memcpy(values, c->pos, 3 * sizeof(double));
    values[3] = c->dist;
    return 1;
}
API void advance(mjModel *m, mjData *d, int n)
{
    for (int i = 0; i < n; ++i)
        mj_step(m, d);
}
